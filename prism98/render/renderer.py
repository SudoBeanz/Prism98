"""OpenGL scene renderer shared by the interactive viewport, the final renderer
and the material preview. All methods require a current OpenGL 3.3 context."""
from __future__ import annotations

import math
import os
from dataclasses import dataclass, field

import numpy as np

from .gl_utils import GL, Program, VertexBuffer, Framebuffer, make_texture_2d
from . import shaders as S
from ..core import mathutil as mu
from ..core.mathutil import srgb_to_linear as lin

TEX_KINDS = {"none": 0, "image": 1, "noise": 2, "checker": 3, "marble": 4, "rings": 5}
MAT_KINDS = {"standard": 0, "terrain": 1, "ocean": 2}
LIGHT_CODES = {"point": 0, "sun": 1, "spot": 2, "area": 3}
DEFAULT_COLOR = (0.72, 0.72, 0.72)


@dataclass
class ViewSetup:
    view: np.ndarray
    proj: np.ndarray
    cam_pos: np.ndarray
    width: int
    height: int


@dataclass
class RenderFlags:
    mode: str = "solid"              # wire | solid | material | rendered
    shadows: bool = False
    reflections: bool = False
    fog: bool = False
    clouds: bool = True
    sky_background: bool = True
    output_linear: bool = False
    shadow_res: int = 2048
    light_jitter: int = -1           # >=0: jitter area/soft light sources (offline)
    hidden: set = field(default_factory=set)
    polygon_offset: bool = False
    ocean_reflection: bool = True
    bg_top: tuple = (0.27, 0.29, 0.33)
    bg_bottom: tuple = (0.12, 0.13, 0.15)


class GpuMesh:
    __slots__ = ("tri", "edges", "revision", "last_used")

    def __init__(self):
        self.tri = None
        self.edges = None
        self.revision = -1
        self.last_used = 0


class GLRenderer:
    def __init__(self):
        self.mesh_prog = Program(S.MESH_VS, S.MESH_FS)
        self.sky_prog = Program(S.SKY_VS, S.SKY_FS)
        self.line_prog = Program(S.LINE_VS, S.LINE_FS)
        self.shadow_prog = Program(S.SHADOW_VS, S.SHADOW_FS)
        self.ssao_prog = Program(S.FULLSCREEN_VS, S.SSAO_FS)
        self.comp_prog = Program(S.FULLSCREEN_VS, S.COMPOSITE_FS)
        self.outline_prog = Program(S.FULLSCREEN_VS, S.OUTLINE_FS)
        self.mask_prog = Program(S.MESH_VS, S.MASK_FS)
        self.empty_vao = GL.glGenVertexArrays(1)
        white = np.full((1, 1, 4), 255, np.uint8)
        flat = np.array([[[128, 128, 255, 255]]], np.uint8)
        self.white_tex = make_texture_2d(1, 1, GL.GL_RGBA8, GL.GL_RGBA, GL.GL_UNSIGNED_BYTE, white)
        self.flat_normal_tex = make_texture_2d(1, 1, GL.GL_RGBA8, GL.GL_RGBA, GL.GL_UNSIGNED_BYTE, flat)
        self.dummy_shadow = Framebuffer(4, 4, colors=(), depth=True, depth_only_shadow=True)
        self.frame = 0
        self._meshes: dict = {}
        self._textures: dict = {}
        self._shadow_fbos: dict = {}
        self._fbos: dict = {}
        self.dyn = VertexBuffer([(0, 3), (1, 4)], dynamic=True)
        self.dyn_pos = VertexBuffer([(0, 3)], dynamic=True)
        self._preview_sphere = None
        self.max_point_size = 64

    # ------------------------------------------------------------ resources
    def begin_frame(self):
        self.frame += 1

    def end_frame(self):
        if self.frame % 120 == 0:
            dead = [k for k, g in self._meshes.items() if self.frame - g.last_used > 600]
            for k in dead:
                g = self._meshes.pop(k)
                if g.tri:
                    g.tri.delete()
                if g.edges:
                    g.edges.delete()

    def gpu_mesh(self, obj) -> GpuMesh:
        mesh = obj.mesh
        key = (mesh.uid, obj.shading, round(obj.smooth_angle, 2))
        g = self._meshes.get(key)
        if g is None:
            g = GpuMesh()
            self._meshes[key] = g
        if g.revision != mesh.revision:
            corners, tri_face = mesh.triangle_corners()
            tris = mesh.loops[corners]
            pos = mesh.vertices[tris].reshape(-1, 3)
            if obj.shading == "flat":
                nrm = np.repeat(mesh.face_normals()[tri_face], 3, axis=0)
            elif obj.shading == "smooth":
                nrm = mesh.vertex_normals()[tris].reshape(-1, 3)
            else:
                nrm = mesh.corner_normals(obj.smooth_angle)[corners].reshape(-1, 3)
            data = np.concatenate([pos, nrm], axis=1).astype(np.float32)
            if g.tri is None:
                g.tri = VertexBuffer([(0, 3), (1, 3)])
            g.tri.upload(data)
            edges, _ = mesh.edges()
            epos = mesh.vertices[edges].reshape(-1, 3).astype(np.float32)
            if g.edges is None:
                g.edges = VertexBuffer([(0, 3)])
            g.edges.upload(epos)
            g.revision = mesh.revision
        g.last_used = self.frame
        return g

    def image_texture(self, path: str, normal=False):
        if not path:
            return self.flat_normal_tex if normal else self.white_tex
        try:
            mtime = os.path.getmtime(path)
        except OSError:
            return self.flat_normal_tex if normal else self.white_tex
        key = (path, mtime)
        tex = self._textures.get(key)
        if tex is None:
            try:
                from PIL import Image
                img = Image.open(path).convert("RGBA")
                if max(img.size) > 4096:
                    img.thumbnail((4096, 4096))
                img = img.transpose(Image.FLIP_TOP_BOTTOM)
                arr = np.asarray(img, dtype=np.uint8)
                tex = make_texture_2d(img.width, img.height, GL.GL_RGBA8, GL.GL_RGBA, GL.GL_UNSIGNED_BYTE,
                                      arr, mipmap=True, repeat=True)
            except Exception:
                tex = self.flat_normal_tex if normal else self.white_tex
            self._textures[key] = tex
        return tex

    def fbo(self, key, w, h, colors, depth=True):
        fb = self._fbos.get(key)
        if fb is None or fb.width != w or fb.height != h:
            if fb is not None:
                fb.delete()
            fb = Framebuffer(w, h, colors=colors, depth=depth)
            self._fbos[key] = fb
        return fb

    def shadow_fbo(self, slot, res):
        fb = self._shadow_fbos.get(slot)
        if fb is None or fb.width != res:
            if fb is not None:
                fb.delete()
            fb = Framebuffer(res, res, colors=(), depth=True, depth_only_shadow=True)
            self._shadow_fbos[slot] = fb
        return fb

    # ------------------------------------------------------------- lights
    def collect_lights(self, scene, flags: RenderFlags):
        env = scene.environment
        res = env.resolved()
        lights = []
        rng = np.random.default_rng(flags.light_jitter) if flags.light_jitter >= 0 else None
        if env.sun_enabled and env.sun_elevation > -6:
            d = env.sun_direction()
            if rng is not None and env.sun_softness > 0:
                d = mu.normalize(d + rng.normal(0, 1, 3) * 0.012 * env.sun_softness)
            fade = float(np.clip((env.sun_elevation + 6) / 8.0, 0, 1))
            lights.append(dict(code=1, pos=d * 1000, dir=-d, color=lin(res["sun_color"]) * env.sun_intensity * fade,
                               params=[0, 0, 0, 0], shadows=env.sun_shadows, soft=env.sun_softness, kind="sun"))
        for oid in scene.order:
            o = scene.objects[oid]
            if o.kind != "light" or o.light is None or oid in flags.hidden or not scene.is_visible(oid):
                continue
            L = o.light
            w = scene.world_matrix(oid)
            pos = w[:3, 3].copy()
            fwd = mu.normalize(-w[:3, 2])
            if rng is not None and L.type in ("point", "spot", "area") and L.shadows:
                if L.type == "area":
                    rx, ry = rng.uniform(-0.5, 0.5, 2) * L.size
                    pos = pos + mu.normalize(w[:3, 0]) * rx + mu.normalize(w[:3, 1]) * ry
                else:
                    pos = pos + rng.normal(0, 1, 3) * 0.05 * L.size * L.softness
            col = lin(L.color) * L.intensity
            if L.type == "sun":
                d = fwd
                if rng is not None:
                    d = mu.normalize(d + rng.normal(0, 1, 3) * 0.012 * L.softness)
                lights.append(dict(code=1, pos=-d * 1000, dir=d, color=col, params=[0, 0, L.range, 0],
                                   shadows=L.shadows, soft=L.softness, kind="sun"))
            elif L.type == "spot":
                half = math.radians(max(L.spot_angle, 1.0) / 2)
                inner = half * (1 - np.clip(L.spot_blend, 0.0, 1.0))
                lights.append(dict(code=2, pos=pos, dir=fwd, color=col,
                                   params=[math.cos(half), math.cos(inner), L.range, 0],
                                   shadows=L.shadows, soft=L.softness, kind="spot", angle=L.spot_angle,
                                   range=L.range))
            elif L.type == "area":
                lights.append(dict(code=3, pos=pos, dir=fwd, color=col * max(L.size, 0.1) ** 2 * 0.5,
                                   params=[0, 0, L.range, 0], shadows=L.shadows, soft=L.softness * (1 + L.size),
                                   kind="area", angle=120.0, range=L.range))
            else:
                lights.append(dict(code=0, pos=pos, dir=fwd, color=col, params=[0, 0, L.range, 0],
                                   shadows=False, soft=1.0, kind="point"))
            if len(lights) >= 16:
                break
        return lights

    def _casters(self, scene, flags):
        out = []
        for oid in scene.order:
            o = scene.objects[oid]
            if not o.is_renderable_mesh or not o.cast_shadows or oid in flags.hidden:
                continue
            if not scene.is_visible(oid):
                continue
            m = scene.material_of(o)
            if m is not None and m.kind == "ocean":
                continue
            out.append(o)
        return out

    def render_shadows(self, scene, lights, flags: RenderFlags):
        casters = self._casters(scene, flags)
        if not casters:
            return
        bmin = np.full(3, np.inf)
        bmax = np.full(3, -np.inf)
        for o in casters:
            lo, hi = scene.world_bounds(o.id)
            bmin = np.minimum(bmin, lo)
            bmax = np.maximum(bmax, hi)
        center = (bmin + bmax) / 2
        radius = max(float(np.linalg.norm(bmax - bmin)) / 2, 0.5)
        slot = 0
        prog = self.shadow_prog
        prog.use()
        GL.glEnable(GL.GL_DEPTH_TEST)
        GL.glDepthMask(GL.GL_TRUE)
        GL.glDisable(GL.GL_BLEND)
        GL.glDisable(GL.GL_CULL_FACE)
        GL.glEnable(GL.GL_POLYGON_OFFSET_FILL)
        GL.glPolygonOffset(2.0, 4.0)
        for L in lights:
            if not L["shadows"] or slot >= 4 or L["kind"] == "point":
                continue
            res = flags.shadow_res
            if L["kind"] == "sun":
                d = L["dir"]
                eye = center - d * radius * 2.5
                view = mu.look_at(eye, center, (0, 1, 0))
                proj = mu.ortho(-radius, radius, -radius, radius, 0.05, radius * 5)
                texel = 2 * radius / res
                soft = 0.8 + 1.6 * L["soft"]
            else:
                pos = L["pos"]
                view = mu.look_at(pos, pos + L["dir"], (0, 1, 0))
                fov = min(L.get("angle", 90.0) + 10.0, 150.0)
                far = L.get("range") or (np.linalg.norm(center - pos) + radius * 2)
                proj = mu.perspective(fov, 1.0, 0.05, max(far, 1.0))
                texel = 0.02 * max(1.0, np.linalg.norm(center - pos) / 10)
                soft = 1.0 + 2.0 * L["soft"]
            fb = self.shadow_fbo(slot, res)
            fb.bind()
            GL.glClear(GL.GL_DEPTH_BUFFER_BIT)
            vp = proj @ view
            for o in casters:
                g = self.gpu_mesh(o)
                prog.m4("uMVP", vp @ scene.world_matrix(o.id))
                g.tri.draw(GL.GL_TRIANGLES)
            slot += 1
            L["params"] = list(L["params"])
            L["params"][3] = slot  # 1-based slot
            L["shadow_mat"] = vp
            L["texel"] = texel
            L["softpx"] = soft
            L["fbo"] = fb
        GL.glDisable(GL.GL_POLYGON_OFFSET_FILL)

    # ------------------------------------------------------------- uniforms
    def _env_uniforms(self, p: Program, scene, flags: RenderFlags):
        env = scene.environment
        res = env.resolved()
        p.v3("uSunDir", env.sun_direction())
        sun_vis = env.sun_enabled and flags.mode in ("material", "rendered")
        p.v3("uSunColor", lin(res["sun_color"]) * (min(env.sun_intensity, 4.0) / 2.6) if sun_vis else np.zeros(3))
        p.v3("uZenith", lin(res["zenith"]))
        p.v3("uHorizon", lin(res["horizon"]))
        p.v3("uGround", lin(res["ground"]))
        p.f("uHorizonOffset", env.horizon_offset)
        p.i("uCloudsOn", 1 if env.clouds_enabled and flags.clouds else 0)
        p.f("uCloudCover", env.cloud_cover)
        p.f("uCloudScale", env.cloud_scale)
        p.f("uCloudSoft", env.cloud_softness)
        p.f("uCloudSeed", env.cloud_seed)
        p.v3("uCloudColor", lin(env.cloud_color))
        p.f("uSunSize", math.radians(max(env.sun_size, 0.1)))
        p.i("uSunVisible", 1 if sun_vis and env.sun_elevation > -3 else 0)
        fog_on = env.fog_enabled and flags.fog and flags.mode == "rendered"
        p.i("uFogOn", 1 if fog_on else 0)
        p.f("uFogDensity", env.fog_density)
        p.f("uFogHeight", env.fog_height)
        p.v3("uFogColor", lin(res["fog_color"]))
        p.f("uExposure", env.exposure)

    def _frame_uniforms(self, p: Program, scene, setup: ViewSetup, flags: RenderFlags, lights,
                        clip=None, refl_tex=None, output_linear=None):
        p.use()
        self._env_uniforms(p, scene, flags)
        p.m4("uView", setup.view)
        p.m4("uProj", setup.proj)
        p.v3("uCamPos", setup.cam_pos)
        p.i("uMode", {"solid": 0, "wire": 0, "material": 1, "rendered": 2}[flags.mode])
        ol = flags.output_linear if output_linear is None else output_linear
        p.i("uOutputLinear", 1 if ol else 0)
        p.v4("uClipPlane", clip if clip is not None else (0, 0, 0, 1))
        env = scene.environment
        res = env.resolved()
        amb_col = lin(env.ambient_color)
        sky_avg = lin(res["zenith"] * 0.45 + res["horizon"] * 0.55)
        p.v3("uAmbSky", sky_avg * env.ambient_intensity * amb_col)
        p.v3("uAmbGround", lin(res["ground"]) * env.ambient_intensity * 0.6 * amb_col)
        p.i("uReflectOn", 1 if (flags.reflections or flags.mode == "material") else 0)
        p.v2("uViewport", (setup.width, setup.height))
        n = len(lights)
        p.i("uNumLights", n)
        if n:
            p.v4_array("uLPos[0]", [list(L["pos"]) + [L["code"]] for L in lights])
            p.v3_array("uLColor[0]", [L["color"] for L in lights])
            p.v3_array("uLDir[0]", [L["dir"] for L in lights])
            p.v4_array("uLParams[0]", [L["params"] for L in lights])
        shadow_lights = [L for L in lights if L.get("fbo") is not None]
        p.i("uShadowsOn", 1 if (shadow_lights and flags.shadows) else 0)
        mats = [np.eye(4)] * 4
        soft = [1.0] * 4
        texel = [0.01] * 4
        for k in range(4):
            unit = 3 + k
            GL.glActiveTexture(GL.GL_TEXTURE0 + unit)
            tex = self.dummy_shadow.depth
            for L in shadow_lights:
                if int(L["params"][3]) - 1 == k:
                    tex = L["fbo"].depth
                    mats[k] = L["shadow_mat"]
                    soft[k] = L["softpx"]
                    texel[k] = L["texel"]
            GL.glBindTexture(GL.GL_TEXTURE_2D, tex)
            p.i(f"uShadow{k}", unit)
        p.m4_array("uShadowMat[0]", mats)
        p.f_array("uShadowSoft[0]", soft)
        p.f_array("uShadowTexel[0]", texel)
        GL.glActiveTexture(GL.GL_TEXTURE2)
        GL.glBindTexture(GL.GL_TEXTURE_2D, refl_tex if refl_tex else self.white_tex)
        p.i("uReflTex", 2)
        p.i("uHasRefl", 1 if refl_tex else 0)
        p.i("uTexImage", 0)
        p.i("uNormalMap", 1)
        p.v4("uTint", (0, 0, 0, 0))

    def _material_uniforms(self, p: Program, mat, yrange):
        if mat is None:
            p.i("uMatKind", 0)
            p.v3("uBase", lin(DEFAULT_COLOR))
            p.f("uRough", 0.55)
            p.f("uMetal", 0.0)
            p.f("uOpacity", 1.0)
            p.v3("uEmission", (0, 0, 0))
            p.i("uTexType", 0)
            p.f("uBump", 0.0)
            p.i("uHasNormalMap", 0)
            GL.glActiveTexture(GL.GL_TEXTURE0)
            GL.glBindTexture(GL.GL_TEXTURE_2D, self.white_tex)
            GL.glActiveTexture(GL.GL_TEXTURE1)
            GL.glBindTexture(GL.GL_TEXTURE_2D, self.flat_normal_tex)
            return
        p.i("uMatKind", MAT_KINDS.get(mat.kind, 0))
        p.v3("uBase", lin(mat.base_color))
        p.f("uRough", float(np.clip(mat.roughness, 0.02, 1.0)))
        p.f("uMetal", mat.metallic)
        p.f("uOpacity", mat.opacity)
        p.v3("uEmission", lin(mat.emission_color) * mat.emission_strength)
        p.i("uTexType", TEX_KINDS.get(mat.texture, 0))
        p.v3("uColor2", lin(mat.color2))
        p.f("uTexScale", max(mat.texture_scale, 1e-3))
        p.v3("uTexOffset", mat.texture_offset)
        p.f("uTexRot", mat.texture_rotation)
        p.i("uWorldMap", 1 if mat.world_mapping else 0)
        p.i("uNoiseDetail", int(np.clip(mat.noise_detail, 1, 8)))
        p.f("uBump", mat.bump_strength)
        has_nm = bool(mat.normal_map_path) and os.path.isfile(mat.normal_map_path)
        p.i("uHasNormalMap", 1 if has_nm else 0)
        p.f("uNormalStrength", mat.normal_strength)
        GL.glActiveTexture(GL.GL_TEXTURE0)
        GL.glBindTexture(GL.GL_TEXTURE_2D, self.image_texture(mat.texture_path) if mat.texture == "image"
                         else self.white_tex)
        GL.glActiveTexture(GL.GL_TEXTURE1)
        GL.glBindTexture(GL.GL_TEXTURE_2D, self.image_texture(mat.normal_map_path, normal=True) if has_nm
                         else self.flat_normal_tex)
        p.v3("uTGrass", lin(mat.t_grass))
        p.v3("uTDirt", lin(mat.t_dirt))
        p.v3("uTRock", lin(mat.t_rock))
        p.v3("uTSnow", lin(mat.t_snow))
        p.v4("uTLevels", (mat.t_dirt_level, mat.t_rock_level, mat.t_snow_level, mat.t_blend))
        p.f("uTSlope", mat.t_slope)
        p.v2("uObjYRange", yrange)
        p.v3("uDeep", lin(mat.o_deep))
        p.v3("uShallow", lin(mat.o_shallow))
        p.f("uWaveScale", mat.o_wave_scale)
        p.f("uWaveHeight", mat.o_wave_height)
        p.f("uReflectivity", mat.o_reflectivity)

    # -------------------------------------------------------------- drawing
    def draw_background(self, scene, setup: ViewSetup, flags: RenderFlags, output_linear=None):
        p = self.sky_prog
        p.use()
        self._env_uniforms(p, scene, flags)
        p.m4("uInvVP", np.linalg.inv(setup.proj @ setup.view))
        ol = flags.output_linear if output_linear is None else output_linear
        p.i("uOutputLinear", 1 if ol else 0)
        use_sky = flags.sky_background and flags.mode in ("material", "rendered")
        p.i("uBackgroundMode", 0 if use_sky else 1)
        p.v3("uBgTop", flags.bg_top)
        p.v3("uBgBottom", flags.bg_bottom)
        GL.glDisable(GL.GL_DEPTH_TEST)
        GL.glDepthMask(GL.GL_FALSE)
        GL.glDisable(GL.GL_BLEND)
        GL.glBindVertexArray(self.empty_vao)
        GL.glDrawArrays(GL.GL_TRIANGLES, 0, 3)
        GL.glDepthMask(GL.GL_TRUE)
        GL.glEnable(GL.GL_DEPTH_TEST)

    def visible_mesh_objects(self, scene, flags):
        out = []
        for oid in scene.order:
            o = scene.objects[oid]
            if o.is_renderable_mesh and oid not in flags.hidden and o.mesh.n_faces and scene.is_visible(oid):
                out.append(o)
        return out

    def draw_objects(self, scene, setup: ViewSetup, flags: RenderFlags, lights, clip=None, refl_tex=None,
                     skip_ocean=False, output_linear=None, mrt=False):
        p = self.mesh_prog
        self._frame_uniforms(p, scene, setup, flags, lights, clip, refl_tex, output_linear)
        objs = self.visible_mesh_objects(scene, flags)
        opaque, transp = [], []
        for o in objs:
            m = scene.material_of(o)
            if skip_ocean and m is not None and m.kind == "ocean":
                continue
            if m is not None and m.opacity < 0.999 and flags.mode != "solid":
                transp.append((o, m))
            else:
                opaque.append((o, m))
        GL.glEnable(GL.GL_DEPTH_TEST)
        GL.glDepthFunc(GL.GL_LESS)
        GL.glDisable(GL.GL_BLEND)
        GL.glDisable(GL.GL_CULL_FACE)
        if flags.polygon_offset:
            GL.glEnable(GL.GL_POLYGON_OFFSET_FILL)
            GL.glPolygonOffset(1.0, 1.0)
        for o, m in opaque:
            self._draw_obj(p, scene, o, m)
        if transp:
            cam = setup.cam_pos
            transp.sort(key=lambda om: -float(np.linalg.norm(scene.world_position(om[0].id) - cam)))
            GL.glEnable(GL.GL_BLEND)
            GL.glBlendFunc(GL.GL_SRC_ALPHA, GL.GL_ONE_MINUS_SRC_ALPHA)
            GL.glDepthMask(GL.GL_FALSE)
            if mrt:
                GL.glDrawBuffers(1, [GL.GL_COLOR_ATTACHMENT0])
            for o, m in transp:
                self._draw_obj(p, scene, o, m)
            if mrt:
                GL.glDrawBuffers(2, [GL.GL_COLOR_ATTACHMENT0, GL.GL_COLOR_ATTACHMENT1])
            GL.glDepthMask(GL.GL_TRUE)
            GL.glDisable(GL.GL_BLEND)
        GL.glDisable(GL.GL_POLYGON_OFFSET_FILL)

    def _draw_obj(self, p, scene, o, m):
        w = scene.world_matrix(o.id)
        g = self.gpu_mesh(o)
        p.m4("uModel", w)
        nm = mu.normal_matrix(w)
        p.m3("uNormalMat", nm)
        p.m3("uNormalMatF", nm)
        p.i("uFlipFacing", 1 if np.linalg.det(w[:3, :3]) < 0 else 0)
        yr = (0.0, 1.0)
        if m is not None and m.kind == "terrain":
            lo, hi = scene.world_bounds(o.id)
            if o.terrain is not None:
                # band levels relative to sea level (0) and terrain max height
                lo_y = min(0.0, lo[1])
                yr = (lo_y, max(hi[1], lo_y + 1e-3))
            else:
                yr = (lo[1], hi[1])
        self._material_uniforms(p, m, yr)
        g.tri.draw(GL.GL_TRIANGLES)

    def draw_mask(self, scene, setup, objs_values):
        """Draw objects into the currently bound R8 target with given mask values."""
        p = self.mask_prog
        p.use()
        p.m4("uView", setup.view)
        p.m4("uProj", setup.proj)
        p.v4("uClipPlane", (0, 0, 0, 1))
        for o, val in objs_values:
            if not o.is_renderable_mesh or not o.mesh.n_faces:
                continue
            g = self.gpu_mesh(o)
            p.m4("uModel", scene.world_matrix(o.id))
            p.m3("uNormalMat", np.eye(3))
            p.f("uMaskValue", val)
            g.tri.draw(GL.GL_TRIANGLES)

    # --------------------------------------------------------- full scene
    def ocean_plane(self, scene, flags):
        for o in self.visible_mesh_objects(scene, flags):
            m = scene.material_of(o)
            if m is not None and m.kind == "ocean":
                lo, hi = scene.world_bounds(o.id)
                return (lo[1] + hi[1]) / 2
        return None

    def render_scene(self, scene, setup: ViewSetup, flags: RenderFlags, target_fbo: int, mrt=False):
        """Render background + objects into target_fbo (already sized to setup)."""
        lights = self.collect_lights(scene, flags) if flags.mode in ("material", "rendered") else []
        if flags.mode == "rendered" and flags.shadows:
            self.render_shadows(scene, lights, flags)
        refl_tex = None
        if flags.mode in ("material", "rendered") and flags.reflections and flags.ocean_reflection:
            h = self.ocean_plane(scene, flags)
            if h is not None and setup.cam_pos[1] > h:
                rw, rh = max(setup.width // 2, 8), max(setup.height // 2, 8)
                rf = self.fbo("refl", rw, rh, (("rgba16f",),))
                rf.bind()
                GL.glClearColor(0, 0, 0, 0)
                GL.glClear(GL.GL_COLOR_BUFFER_BIT | GL.GL_DEPTH_BUFFER_BIT)
                R = mu.reflect_y(h)
                cam = setup.cam_pos.copy()
                cam[1] = 2 * h - cam[1]
                rsetup = ViewSetup(setup.view @ R, setup.proj, cam, setup.width, setup.height)
                self.draw_background(scene, rsetup, flags, output_linear=True)
                GL.glEnable(GL.GL_CLIP_DISTANCE0)
                self.draw_objects(scene, rsetup, flags, lights, clip=(0, 1, 0, -h + 0.01), skip_ocean=True,
                                  output_linear=True)
                GL.glDisable(GL.GL_CLIP_DISTANCE0)
                refl_tex = rf.colors[0]
        GL.glBindFramebuffer(GL.GL_FRAMEBUFFER, target_fbo)
        GL.glViewport(0, 0, setup.width, setup.height)
        GL.glClearColor(0, 0, 0, 1)
        GL.glClear(GL.GL_COLOR_BUFFER_BIT | GL.GL_DEPTH_BUFFER_BIT)
        self.draw_background(scene, setup, flags)
        if flags.mode != "wire":
            self.draw_objects(scene, setup, flags, lights, refl_tex=refl_tex, mrt=mrt)
        return lights

    # ------------------------------------------------------ offline pass
    def render_to_array(self, scene, setup: ViewSetup, flags: RenderFlags, ao=False, ao_strength=0.8,
                        ao_radius=0.6, seed=0.0) -> np.ndarray:
        w, h = setup.width, setup.height
        main = self.fbo("off_main", w, h, (("rgba16f",), ("rgba8",)))
        self.render_scene(scene, setup, flags, main.fbo, mrt=True)
        final = self.fbo("off_final", w, h, (("rgba16f",),), depth=False)
        if ao:
            aof = self.fbo("off_ao", w, h, (("rgba8",),), depth=False)
            aof.bind()
            p = self.ssao_prog
            p.use()
            GL.glActiveTexture(GL.GL_TEXTURE0)
            GL.glBindTexture(GL.GL_TEXTURE_2D, main.depth)
            GL.glActiveTexture(GL.GL_TEXTURE1)
            GL.glBindTexture(GL.GL_TEXTURE_2D, main.colors[1])
            p.i("uDepth", 0)
            p.i("uNormal", 1)
            p.m4("uProj", setup.proj)
            p.m4("uInvProj", np.linalg.inv(setup.proj))
            p.f("uRadius", ao_radius)
            p.f("uSeed", seed)
            rng = np.random.default_rng(7)
            k = []
            for i in range(16):
                v = rng.normal(0, 1, 3)
                v[2] = abs(v[2]) + 0.15
                v = v / np.linalg.norm(v) * rng.uniform(0.1, 1.0)
                s = i / 16.0
                v *= 0.1 + 0.9 * s * s
                k.append(v)
            p.v3_array("uKernel[0]", k)
            GL.glDisable(GL.GL_DEPTH_TEST)
            GL.glBindVertexArray(self.empty_vao)
            GL.glDrawArrays(GL.GL_TRIANGLES, 0, 3)
        final.bind()
        p = self.comp_prog
        p.use()
        GL.glDisable(GL.GL_DEPTH_TEST)
        GL.glDisable(GL.GL_BLEND)
        GL.glActiveTexture(GL.GL_TEXTURE0)
        GL.glBindTexture(GL.GL_TEXTURE_2D, main.colors[0])
        p.i("uColor", 0)
        GL.glActiveTexture(GL.GL_TEXTURE1)
        GL.glBindTexture(GL.GL_TEXTURE_2D, self._fbos["off_ao"].colors[0] if ao else self.white_tex)
        p.i("uAO", 1)
        p.i("uUseAO", 1 if ao else 0)
        p.f("uAOStrength", ao_strength)
        GL.glBindVertexArray(self.empty_vao)
        GL.glDrawArrays(GL.GL_TRIANGLES, 0, 3)
        GL.glReadBuffer(GL.GL_COLOR_ATTACHMENT0)
        data = GL.glReadPixels(0, 0, w, h, GL.GL_RGBA, GL.GL_FLOAT)
        arr = np.frombuffer(data, dtype=np.float32).reshape(h, w, 4)[::-1].copy()
        GL.glEnable(GL.GL_DEPTH_TEST)
        GL.glBindFramebuffer(GL.GL_FRAMEBUFFER, 0)
        return arr

    # ---------------------------------------------------- material preview
    def render_material_preview(self, material, size=160) -> np.ndarray:
        from ..core.scene import Scene, SceneObject
        from ..modeling.primitives import uv_sphere, plane
        sc = Scene()
        if self._preview_sphere is None:
            self._preview_sphere = uv_sphere(1.0, 64, 32)
        o = SceneObject("Preview", "mesh", self._preview_sphere)
        o.shading = "smooth"
        mat = material.copy()
        sc.materials[mat.id] = mat
        o.material = mat.id
        sc.add(o)
        if mat.kind == "terrain":
            from ..terrain.generator import settings_for_preset, generate_mesh
            s = settings_for_preset("mountains", 3)
            s.resolution, s.size, s.height = 64, 3.0, 1.4
            o.mesh = generate_mesh(s)
            o.position = np.array([0.0, -0.7, 0.0])
            o.terrain = s
        elif mat.kind == "ocean":
            o.mesh = plane(12.0, 1)
            o.position = np.array([0.0, -0.4, 0.0])
        env = sc.environment
        env.clouds_enabled = mat.kind == "ocean"
        env.fog_enabled = False
        env.sun_elevation = 38
        env.sun_azimuth = 150
        env.sun_shadows = False
        ss = 2
        w = h = size * ss
        eye = np.array([0.0, 0.9, 3.4]) if mat.kind != "ocean" else np.array([0.0, 0.9, 4.0])
        view = mu.look_at(eye, (0, 0, 0))
        proj = mu.perspective(36, 1.0, 0.05, 200)
        setup = ViewSetup(view, proj, eye, w, h)
        flags = RenderFlags(mode="rendered", shadows=False, reflections=True, fog=False,
                            ocean_reflection=False)
        arr = self.render_to_array(sc, setup, flags, ao=False)
        arr = arr.reshape(size, ss, size, ss, 4).mean(axis=(1, 3))
        return np.clip(arr[..., :3], 0, 1)

    # -------------------------------------------------------- helpers
    def draw_lines(self, mvp, positions, colors, mode=None, point_size=1.0, round_points=False,
                   fade_center=None, fade_dist=0.0):
        if positions is None or len(positions) == 0:
            return
        mode = GL.GL_LINES if mode is None else mode
        pos = np.asarray(positions, dtype=np.float32).reshape(-1, 3)
        col = np.asarray(colors, dtype=np.float32)
        if col.ndim == 1:
            col = np.broadcast_to(col, (len(pos), 4))
        data = np.concatenate([pos, col.reshape(-1, 4)], axis=1)
        p = self.line_prog
        p.use()
        p.m4("uMVP", mvp)
        p.f("uPointSize", point_size)
        p.v4("uColorMul", (1, 1, 1, 1))
        p.i("uRoundPoints", 1 if round_points else 0)
        p.v3("uFadeCenter", fade_center if fade_center is not None else (0, 0, 0))
        p.f("uFadeDist", fade_dist)
        self.dyn.upload(data)
        self.dyn.draw(mode)

    def draw_edges(self, mvp, gpu: GpuMesh, color):
        p = self.line_prog
        p.use()
        p.m4("uMVP", mvp)
        p.v4("uColorMul", (1, 1, 1, 1))
        p.i("uRoundPoints", 0)
        p.f("uFadeDist", 0.0)
        GL.glBindVertexArray(gpu.edges.vao)
        GL.glDisableVertexAttribArray(1)
        GL.glVertexAttrib4f(1, *color)
        gpu.edges.draw(GL.GL_LINES)

    def fullscreen_outline(self, mask_tex, sel_color, active_color):
        p = self.outline_prog
        p.use()
        GL.glActiveTexture(GL.GL_TEXTURE0)
        GL.glBindTexture(GL.GL_TEXTURE_2D, mask_tex)
        p.i("uMask", 0)
        p.v4("uColorSel", sel_color)
        p.v4("uColorActive", active_color)
        GL.glDisable(GL.GL_DEPTH_TEST)
        GL.glEnable(GL.GL_BLEND)
        GL.glBlendFunc(GL.GL_SRC_ALPHA, GL.GL_ONE_MINUS_SRC_ALPHA)
        GL.glBindVertexArray(self.empty_vao)
        GL.glDrawArrays(GL.GL_TRIANGLES, 0, 3)
        GL.glDisable(GL.GL_BLEND)
        GL.glEnable(GL.GL_DEPTH_TEST)
