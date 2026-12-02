"""Thin helpers around PyOpenGL: shader programs, framebuffers, textures, buffers."""
from __future__ import annotations

import ctypes
import os

import OpenGL

OpenGL.ERROR_CHECKING = bool(os.environ.get("PRISM98_GL_DEBUG"))
OpenGL.ERROR_LOGGING = False
from OpenGL import GL  # noqa: E402
import numpy as np  # noqa: E402


class ShaderError(RuntimeError):
    pass


def _compile(src: str, kind) -> int:
    sh = GL.glCreateShader(kind)
    GL.glShaderSource(sh, src)
    GL.glCompileShader(sh)
    if not GL.glGetShaderiv(sh, GL.GL_COMPILE_STATUS):
        log = GL.glGetShaderInfoLog(sh)
        log = log.decode(errors="replace") if isinstance(log, bytes) else str(log)
        lines = src.splitlines()
        raise ShaderError(f"Shader compile error:\n{log}\n" + "\n".join(
            f"{i + 1:4d}: {l}" for i, l in enumerate(lines)))
    return sh


class Program:
    def __init__(self, vs: str, fs: str):
        v = _compile(vs, GL.GL_VERTEX_SHADER)
        f = _compile(fs, GL.GL_FRAGMENT_SHADER)
        self.id = GL.glCreateProgram()
        GL.glAttachShader(self.id, v)
        GL.glAttachShader(self.id, f)
        GL.glLinkProgram(self.id)
        if not GL.glGetProgramiv(self.id, GL.GL_LINK_STATUS):
            log = GL.glGetProgramInfoLog(self.id)
            raise ShaderError(f"Program link error: {log}")
        GL.glDeleteShader(v)
        GL.glDeleteShader(f)
        self._loc = {}

    def use(self):
        GL.glUseProgram(self.id)

    def loc(self, name: str) -> int:
        l = self._loc.get(name)
        if l is None:
            l = GL.glGetUniformLocation(self.id, name)
            self._loc[name] = l
        return l

    def i(self, name, v):
        l = self.loc(name)
        if l >= 0:
            GL.glUniform1i(l, int(v))

    def f(self, name, v):
        l = self.loc(name)
        if l >= 0:
            GL.glUniform1f(l, float(v))

    def v2(self, name, v):
        l = self.loc(name)
        if l >= 0:
            GL.glUniform2f(l, float(v[0]), float(v[1]))

    def v3(self, name, v):
        l = self.loc(name)
        if l >= 0:
            GL.glUniform3f(l, float(v[0]), float(v[1]), float(v[2]))

    def v4(self, name, v):
        l = self.loc(name)
        if l >= 0:
            GL.glUniform4f(l, float(v[0]), float(v[1]), float(v[2]), float(v[3]))

    def m3(self, name, m):
        l = self.loc(name)
        if l >= 0:
            GL.glUniformMatrix3fv(l, 1, GL.GL_TRUE, np.ascontiguousarray(m, dtype=np.float32))

    def m4(self, name, m):
        l = self.loc(name)
        if l >= 0:
            GL.glUniformMatrix4fv(l, 1, GL.GL_TRUE, np.ascontiguousarray(m, dtype=np.float32))

    def m4_array(self, name, ms):
        l = self.loc(name)
        if l >= 0 and len(ms):
            arr = np.ascontiguousarray(np.stack(ms), dtype=np.float32)
            GL.glUniformMatrix4fv(l, len(ms), GL.GL_TRUE, arr)

    def v3_array(self, name, arr):
        l = self.loc(name)
        if l >= 0 and len(arr):
            a = np.ascontiguousarray(arr, dtype=np.float32).reshape(-1, 3)
            GL.glUniform3fv(l, len(a), a)

    def v4_array(self, name, arr):
        l = self.loc(name)
        if l >= 0 and len(arr):
            a = np.ascontiguousarray(arr, dtype=np.float32).reshape(-1, 4)
            GL.glUniform4fv(l, len(a), a)

    def f_array(self, name, arr):
        l = self.loc(name)
        if l >= 0 and len(arr):
            a = np.ascontiguousarray(arr, dtype=np.float32).ravel()
            GL.glUniform1fv(l, len(a), a)


class VertexBuffer:
    """A VAO with one interleaved float32 VBO. layout: list of (location, components)."""

    def __init__(self, layout, data=None, dynamic=False):
        self.layout = layout
        self.stride = sum(c for _, c in layout) * 4
        self.vao = GL.glGenVertexArrays(1)
        self.vbo = GL.glGenBuffers(1)
        self.count = 0
        self.dynamic = dynamic
        GL.glBindVertexArray(self.vao)
        GL.glBindBuffer(GL.GL_ARRAY_BUFFER, self.vbo)
        off = 0
        for loc, comps in layout:
            GL.glEnableVertexAttribArray(loc)
            GL.glVertexAttribPointer(loc, comps, GL.GL_FLOAT, GL.GL_FALSE, self.stride, ctypes.c_void_p(off))
            off += comps * 4
        GL.glBindVertexArray(0)
        if data is not None:
            self.upload(data)

    def upload(self, data: np.ndarray):
        data = np.ascontiguousarray(data, dtype=np.float32)
        GL.glBindBuffer(GL.GL_ARRAY_BUFFER, self.vbo)
        GL.glBufferData(GL.GL_ARRAY_BUFFER, data.nbytes, data if data.nbytes else None,
                        GL.GL_DYNAMIC_DRAW if self.dynamic else GL.GL_STATIC_DRAW)
        self.count = int(data.size * 4 // self.stride) if data.size else 0

    def draw(self, mode, first=0, count=None):
        n = self.count if count is None else count
        if n <= 0:
            return
        GL.glBindVertexArray(self.vao)
        GL.glDrawArrays(mode, first, n)

    def delete(self):
        try:
            GL.glDeleteBuffers(1, [self.vbo])
            GL.glDeleteVertexArrays(1, [self.vao])
        except Exception:
            pass


def make_texture_2d(width, height, internal, fmt, typ, data=None, linear=True, mipmap=False, repeat=False):
    tex = GL.glGenTextures(1)
    GL.glBindTexture(GL.GL_TEXTURE_2D, tex)
    GL.glTexImage2D(GL.GL_TEXTURE_2D, 0, internal, width, height, 0, fmt, typ, data)
    filt = GL.GL_LINEAR if linear else GL.GL_NEAREST
    GL.glTexParameteri(GL.GL_TEXTURE_2D, GL.GL_TEXTURE_MIN_FILTER,
                       GL.GL_LINEAR_MIPMAP_LINEAR if mipmap else filt)
    GL.glTexParameteri(GL.GL_TEXTURE_2D, GL.GL_TEXTURE_MAG_FILTER, filt)
    wrap = GL.GL_REPEAT if repeat else GL.GL_CLAMP_TO_EDGE
    GL.glTexParameteri(GL.GL_TEXTURE_2D, GL.GL_TEXTURE_WRAP_S, wrap)
    GL.glTexParameteri(GL.GL_TEXTURE_2D, GL.GL_TEXTURE_WRAP_T, wrap)
    if mipmap:
        GL.glGenerateMipmap(GL.GL_TEXTURE_2D)
    return tex


def make_shadow_texture(size):
    tex = make_texture_2d(size, size, GL.GL_DEPTH_COMPONENT24, GL.GL_DEPTH_COMPONENT, GL.GL_FLOAT, None)
    GL.glTexParameteri(GL.GL_TEXTURE_2D, GL.GL_TEXTURE_COMPARE_MODE, GL.GL_COMPARE_REF_TO_TEXTURE)
    GL.glTexParameteri(GL.GL_TEXTURE_2D, GL.GL_TEXTURE_COMPARE_FUNC, GL.GL_LEQUAL)
    return tex


class Framebuffer:
    """FBO with optional colour attachments (formats list) and a depth texture."""

    def __init__(self, width, height, colors=(("rgba16f",),), depth=True, depth_only_shadow=False):
        self.width = int(width)
        self.height = int(height)
        self.fbo = GL.glGenFramebuffers(1)
        GL.glBindFramebuffer(GL.GL_FRAMEBUFFER, self.fbo)
        self.colors = []
        bufs = []
        for i, spec in enumerate(colors):
            fmt = spec[0]
            if fmt == "rgba16f":
                t = make_texture_2d(self.width, self.height, GL.GL_RGBA16F, GL.GL_RGBA, GL.GL_FLOAT)
            elif fmt == "rgba8":
                t = make_texture_2d(self.width, self.height, GL.GL_RGBA8, GL.GL_RGBA, GL.GL_UNSIGNED_BYTE)
            elif fmt == "r8":
                t = make_texture_2d(self.width, self.height, GL.GL_R8, GL.GL_RED, GL.GL_UNSIGNED_BYTE, linear=False)
            else:
                raise ValueError(fmt)
            GL.glFramebufferTexture2D(GL.GL_FRAMEBUFFER, GL.GL_COLOR_ATTACHMENT0 + i, GL.GL_TEXTURE_2D, t, 0)
            self.colors.append(t)
            bufs.append(GL.GL_COLOR_ATTACHMENT0 + i)
        self.depth = None
        if depth:
            if depth_only_shadow:
                self.depth = make_shadow_texture(self.width)
            else:
                self.depth = make_texture_2d(self.width, self.height, GL.GL_DEPTH_COMPONENT24,
                                             GL.GL_DEPTH_COMPONENT, GL.GL_FLOAT, None, linear=False)
            GL.glFramebufferTexture2D(GL.GL_FRAMEBUFFER, GL.GL_DEPTH_ATTACHMENT, GL.GL_TEXTURE_2D, self.depth, 0)
        if bufs:
            GL.glDrawBuffers(len(bufs), bufs)
        else:
            GL.glDrawBuffer(GL.GL_NONE)
            GL.glReadBuffer(GL.GL_NONE)
        status = GL.glCheckFramebufferStatus(GL.GL_FRAMEBUFFER)
        if status != GL.GL_FRAMEBUFFER_COMPLETE:
            raise RuntimeError(f"Framebuffer incomplete: {status}")

    def bind(self):
        GL.glBindFramebuffer(GL.GL_FRAMEBUFFER, self.fbo)
        GL.glViewport(0, 0, self.width, self.height)

    def delete(self):
        try:
            GL.glDeleteFramebuffers(1, [self.fbo])
            texs = list(self.colors) + ([self.depth] if self.depth else [])
            if texs:
                GL.glDeleteTextures(len(texs), texs)
        except Exception:
            pass
