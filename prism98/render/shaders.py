"""GLSL 3.30 shader sources."""

COMMON = r"""
const float PI = 3.14159265;
uniform vec3 uSunDir;
uniform vec3 uSunColor;
uniform vec3 uZenith;
uniform vec3 uHorizon;
uniform vec3 uGround;
uniform float uHorizonOffset;
uniform int uCloudsOn;
uniform float uCloudCover;
uniform float uCloudScale;
uniform float uCloudSoft;
uniform float uCloudSeed;
uniform vec3 uCloudColor;
uniform float uSunSize;
uniform int uSunVisible;
uniform int uFogOn;
uniform float uFogDensity;
uniform float uFogHeight;
uniform vec3 uFogColor;

float hash13(vec3 p) {
    p = fract(p * 0.1031);
    p += dot(p, p.zyx + 31.32);
    return fract((p.x + p.y) * p.z);
}
float hash12(vec2 p) {
    vec3 p3 = fract(vec3(p.xyx) * 0.1031);
    p3 += dot(p3, p3.yzx + 33.33);
    return fract((p3.x + p3.y) * p3.z);
}
float vnoise3(vec3 p) {
    vec3 i = floor(p);
    vec3 f = fract(p);
    vec3 u = f * f * (3.0 - 2.0 * f);
    float a = hash13(i), b = hash13(i + vec3(1,0,0)), c = hash13(i + vec3(0,1,0)), d = hash13(i + vec3(1,1,0));
    float e = hash13(i + vec3(0,0,1)), f1 = hash13(i + vec3(1,0,1)), g = hash13(i + vec3(0,1,1)), h = hash13(i + vec3(1,1,1));
    return mix(mix(mix(a,b,u.x), mix(c,d,u.x), u.y), mix(mix(e,f1,u.x), mix(g,h,u.x), u.y), u.z);
}
float fbm3(vec3 p, int oct) {
    float s = 0.0, a = 0.5, n = 0.0;
    for (int i = 0; i < 8; i++) {
        if (i >= oct) break;
        s += a * vnoise3(p);
        n += a;
        p = p * 2.03 + vec3(1.7, 9.2, 3.1);
        a *= 0.5;
    }
    return s / max(n, 1e-4);
}
float vnoise2(vec2 p) {
    vec2 i = floor(p);
    vec2 f = fract(p);
    vec2 u = f * f * (3.0 - 2.0 * f);
    return mix(mix(hash12(i), hash12(i + vec2(1,0)), u.x), mix(hash12(i + vec2(0,1)), hash12(i + vec2(1,1)), u.x), u.y);
}
float fbm2(vec2 p, int oct) {
    float s = 0.0, a = 0.5, n = 0.0;
    mat2 r = mat2(0.8, -0.6, 0.6, 0.8);
    for (int i = 0; i < 8; i++) {
        if (i >= oct) break;
        s += a * vnoise2(p);
        n += a;
        p = r * p * 2.02 + vec2(3.1, 1.7);
        a *= 0.5;
    }
    return s / n;
}

vec3 skyColor(vec3 d, bool withSun) {
    float h = d.y - uHorizonOffset;
    vec3 col;
    if (h >= 0.0) {
        float t = pow(clamp(h, 0.0, 1.0), 0.45);
        col = mix(uHorizon, uZenith, t);
    } else {
        float t = pow(clamp(-h * 3.0, 0.0, 1.0), 0.6);
        col = mix(uHorizon * 0.9, uGround, t);
    }
    float s = max(dot(d, uSunDir), 0.0);
    col += uSunColor * (0.18 * pow(s, 5.0) + 0.25 * pow(s, 64.0)) * (1.0 - 0.5 * clamp(h * 2.0, 0.0, 1.0));
    if (uCloudsOn == 1 && h > 0.0) {
        vec2 p = d.xz / (h + 0.10) * (0.55 * uCloudScale) + vec2(uCloudSeed * 13.1, uCloudSeed * 7.7);
        float n = fbm2(p, 6);
        float th = 1.0 - uCloudCover;
        float c = smoothstep(th - uCloudSoft * 0.5, th + uCloudSoft * 0.5 + 0.02, n);
        float n2 = fbm2(p + normalize(uSunDir.xz + vec2(1e-4)) * 0.18, 6);
        float lit = clamp(0.75 + (n - n2) * 4.0, 0.25, 1.3);
        vec3 amb = mix(uHorizon, uZenith, 0.4);
        vec3 cc = uCloudColor * (uSunColor * 0.45 * lit + amb * 0.75);
        cc += uSunColor * 0.6 * pow(s, 12.0) * (1.0 - c);
        float fade = smoothstep(0.0, 0.18, h);
        col = mix(col, cc, c * fade);
    }
    if (withSun && uSunVisible == 1) {
        float cs = cos(uSunSize);
        float disk = smoothstep(cs, mix(cs, 1.0, 0.35), dot(d, uSunDir));
        col += uSunColor * disk * 6.0;
    }
    if (uFogOn == 1) {
        float haze = exp(-max(h, 0.0) * 10.0) * clamp(uFogDensity * 60.0, 0.0, 0.85);
        col = mix(col, uFogColor, haze);
    }
    return col;
}

uniform float uExposure;
vec3 softClip(vec3 c) {
    const float k = 0.78;
    vec3 over = max(c - k, 0.0);
    return min(c, vec3(k)) + (1.0 - k) * (1.0 - exp(-over / (1.0 - k)));
}
vec3 displayColor(vec3 lin) {
    vec3 c = softClip(lin * uExposure);
    return pow(max(c, 0.0), vec3(1.0 / 2.2));
}
"""

MESH_VS = r"""#version 330 core
layout(location = 0) in vec3 aPos;
layout(location = 1) in vec3 aNormal;
uniform mat4 uModel;
uniform mat4 uView;
uniform mat4 uProj;
uniform mat3 uNormalMat;
uniform vec4 uClipPlane;
out vec3 vWorld;
out vec3 vNormal;
out vec3 vLocal;
out vec3 vLocalN;
void main() {
    vec4 w = uModel * vec4(aPos, 1.0);
    vWorld = w.xyz;
    vNormal = uNormalMat * aNormal;
    vLocal = aPos;
    vLocalN = aNormal;
    gl_ClipDistance[0] = dot(w, uClipPlane);
    gl_Position = uProj * uView * w;
}
"""

MESH_FS = r"""#version 330 core
""" + COMMON + r"""
in vec3 vWorld;
in vec3 vNormal;
in vec3 vLocal;
in vec3 vLocalN;
layout(location = 0) out vec4 fragColor;
layout(location = 1) out vec4 fragNormal;

uniform int uMode;          // 0 solid, 1 material preview, 2 rendered
uniform int uOutputLinear;
uniform vec3 uCamPos;
uniform mat4 uView;
uniform int uFlipFacing;

uniform int uMatKind;       // 0 standard, 1 terrain, 2 ocean
uniform vec3 uBase;
uniform float uRough;
uniform float uMetal;
uniform float uOpacity;
uniform vec3 uEmission;
uniform int uTexType;       // 0 none 1 image 2 noise 3 checker 4 marble 5 rings
uniform vec3 uColor2;
uniform float uTexScale;
uniform vec3 uTexOffset;
uniform float uTexRot;
uniform int uWorldMap;
uniform int uNoiseDetail;
uniform sampler2D uTexImage;
uniform float uBump;
uniform sampler2D uNormalMap;
uniform int uHasNormalMap;
uniform float uNormalStrength;

uniform vec3 uTGrass;
uniform vec3 uTDirt;
uniform vec3 uTRock;
uniform vec3 uTSnow;
uniform vec4 uTLevels;
uniform float uTSlope;
uniform vec2 uObjYRange;

uniform vec3 uDeep;
uniform vec3 uShallow;
uniform float uWaveScale;
uniform float uWaveHeight;
uniform float uReflectivity;
uniform sampler2D uReflTex;
uniform int uHasRefl;
uniform vec2 uViewport;

#define MAXL 16
uniform int uNumLights;
uniform vec4 uLPos[MAXL];
uniform vec3 uLColor[MAXL];
uniform vec3 uLDir[MAXL];
uniform vec4 uLParams[MAXL];

uniform int uShadowsOn;
uniform sampler2DShadow uShadow0;
uniform sampler2DShadow uShadow1;
uniform sampler2DShadow uShadow2;
uniform sampler2DShadow uShadow3;
uniform mat4 uShadowMat[4];
uniform float uShadowSoft[4];
uniform float uShadowTexel[4];

uniform vec3 uAmbSky;
uniform vec3 uAmbGround;
uniform int uReflectOn;
uniform vec4 uTint;

float shadowTap(int slot, vec3 c) {
    if (slot == 0) return texture(uShadow0, c);
    if (slot == 1) return texture(uShadow1, c);
    if (slot == 2) return texture(uShadow2, c);
    return texture(uShadow3, c);
}

const vec2 POISSON[12] = vec2[](
    vec2(-0.326, -0.406), vec2(-0.840, -0.074), vec2(-0.696, 0.457), vec2(-0.203, 0.621),
    vec2(0.962, -0.195), vec2(0.473, -0.480), vec2(0.519, 0.767), vec2(0.185, -0.893),
    vec2(0.507, 0.064), vec2(0.896, 0.412), vec2(-0.322, -0.933), vec2(-0.792, -0.598));

float shadowFactor(int slot, vec3 P, vec3 N, vec3 L) {
    float texel = uShadowTexel[slot];
    float ndl = clamp(dot(N, L), 0.0, 1.0);
    vec3 offP = P + N * texel * (1.5 + 2.0 * (1.0 - ndl));
    vec4 sc = uShadowMat[slot] * vec4(offP, 1.0);
    sc.xyz /= sc.w;
    sc.xyz = sc.xyz * 0.5 + 0.5;
    if (sc.x <= 0.0 || sc.x >= 1.0 || sc.y <= 0.0 || sc.y >= 1.0 || sc.z >= 1.0) return 1.0;
    float rad = uShadowSoft[slot];
    float rot = hash12(gl_FragCoord.xy) * 6.2831;
    mat2 R = mat2(cos(rot), -sin(rot), sin(rot), cos(rot));
    float s = 0.0;
    vec2 ts = vec2(1.0) / vec2(textureSize(uShadow0, 0));
    if (slot == 1) ts = vec2(1.0) / vec2(textureSize(uShadow1, 0));
    if (slot == 2) ts = vec2(1.0) / vec2(textureSize(uShadow2, 0));
    if (slot == 3) ts = vec2(1.0) / vec2(textureSize(uShadow3, 0));
    for (int i = 0; i < 12; i++) {
        vec2 o = R * POISSON[i] * rad * ts;
        s += shadowTap(slot, vec3(sc.xy + o, sc.z - 0.0005));
    }
    return s / 12.0;
}

vec3 rotY(vec3 p, float a) {
    float c = cos(a), s = sin(a);
    return vec3(c * p.x + s * p.z, p.y, -s * p.x + c * p.z);
}

vec4 triplanar(sampler2D tex, vec3 p, vec3 n) {
    vec3 w = pow(abs(n), vec3(4.0));
    w /= (w.x + w.y + w.z + 1e-5);
    return texture(tex, p.zy) * w.x + texture(tex, p.xz) * w.y + texture(tex, p.xy) * w.z;
}

vec3 triplanarNormal(sampler2D tex, vec3 p, vec3 n, float strength) {
    vec3 w = pow(abs(n), vec3(4.0));
    w /= (w.x + w.y + w.z + 1e-5);
    vec3 tx = texture(tex, p.zy).xyz * 2.0 - 1.0;
    vec3 ty = texture(tex, p.xz).xyz * 2.0 - 1.0;
    vec3 tz = texture(tex, p.xy).xyz * 2.0 - 1.0;
    tx.xy *= strength; ty.xy *= strength; tz.xy *= strength;
    // whiteout blend
    tx = vec3(tx.xy + n.zy, abs(tx.z) * n.x);
    ty = vec3(ty.xy + n.xz, abs(ty.z) * n.y);
    tz = vec3(tz.xy + n.xy, abs(tz.z) * n.z);
    return normalize(tx.zyx * w.x + ty.xzy * w.y + tz.xyz * w.z);
}

vec3 bumpNormal(vec3 N, vec3 P, float h, float strength) {
    vec3 dpdx = dFdx(P);
    vec3 dpdy = dFdy(P);
    float dhx = dFdx(h);
    float dhy = dFdy(h);
    vec3 r1 = cross(dpdy, N);
    vec3 r2 = cross(N, dpdx);
    float det = dot(dpdx, r1);
    if (abs(det) < 1e-12) return N;
    vec3 grad = sign(det) * (dhx * r1 + dhy * r2);
    return normalize(abs(det) * N - grad * strength);
}

float D_GGX(float NdH, float a) {
    float a2 = a * a;
    float d = NdH * NdH * (a2 - 1.0) + 1.0;
    return a2 / (PI * d * d + 1e-7);
}
float G_Smith(float NdV, float NdL, float r) {
    float k = (r + 1.0) * (r + 1.0) / 8.0;
    return (NdV / (NdV * (1.0 - k) + k)) * (NdL / (NdL * (1.0 - k) + k));
}

float oceanH(vec2 p) {
    float h = fbm2(p * 0.9, 5);
    h += 0.5 * sin(p.x * 1.3 + p.y * 0.7) * 0.15 + 0.5 * sin(p.y * 1.7 - p.x * 0.4) * 0.1;
    return h;
}

vec3 linear(vec3 c) { return pow(max(c, 0.0), vec3(2.2)); }

void main() {
    vec3 N = normalize(vNormal);
    bool front = gl_FrontFacing;
    if (uFlipFacing == 1) front = !front;
    if (!front) N = -N;
    vec3 V = uCamPos - vWorld;
    float camDist = length(V);
    V /= max(camDist, 1e-6);

    vec3 albedo = uBase;
    float rough = uRough;
    float metal = uMetal;
    float alpha = uOpacity;
    vec3 Nl = normalize(vLocalN);

    // ---------------- texture coordinates
    vec3 tp = (uWorldMap == 1) ? vWorld : vLocal;
    vec3 tn = (uWorldMap == 1) ? N : Nl;
    tp = rotY(tp, radians(uTexRot)) * uTexScale + uTexOffset;
    float height = 0.0;
    bool hasHeight = false;

    if (uMode == 0) {
        vec3 L1 = normalize(vec3(0.45, 0.8, 0.55));
        vec3 L2 = normalize(vec3(-0.6, 0.3, -0.4));
        float d = max(dot(N, L1), 0.0) * 0.75 + max(dot(N, L2), 0.0) * 0.22 + 0.22 + 0.1 * N.y;
        vec3 base = albedo;
        if (uMatKind == 1) base = mix(uTGrass, uTRock, clamp((vWorld.y - uObjYRange.x) / max(uObjYRange.y - uObjYRange.x, 1e-3), 0.0, 1.0));
        if (uMatKind == 2) base = uShallow;
        vec3 c = base * d + uEmission * 0.5;
        c = mix(c, uTint.rgb, uTint.a);
        fragColor = vec4(pow(max(c, 0.0), vec3(1.0 / 2.2)), max(alpha, 0.35));
        fragNormal = vec4(normalize(mat3(uView) * N) * 0.5 + 0.5, 1.0);
        return;
    }

    if (uMatKind == 0) {
        if (uTexType == 1) {
            vec4 c = triplanar(uTexImage, tp, tn);
            albedo = linear(c.rgb) * uBase;   // base colour tints the image
            height = dot(c.rgb, vec3(0.299, 0.587, 0.114));
            hasHeight = true;
        } else if (uTexType == 2) {
            float n = fbm3(tp * 2.0, uNoiseDetail);
            n = smoothstep(0.2, 0.8, n);
            albedo = mix(uBase, uColor2, n);
            height = n;
            hasHeight = true;
        } else if (uTexType == 3) {
            vec3 q = floor(tp * 2.0 + 1e-4);
            float ch = mod(q.x + q.y + q.z, 2.0);
            albedo = mix(uBase, uColor2, ch);
            height = ch;
        } else if (uTexType == 4) {
            float n = fbm3(tp * 1.5, uNoiseDetail);
            float t = 0.5 + 0.5 * sin((tp.x + tp.y * 0.5) * 3.0 + n * 9.0);
            t = pow(t, 3.0);
            albedo = mix(uBase, uColor2, t);
            height = t;
            hasHeight = true;
        } else if (uTexType == 5) {
            float n = fbm3(tp * 1.2, 3);
            float r = length(tp.xz) * 6.0 + n * 3.0;
            float t = smoothstep(0.3, 0.7, fract(r));
            albedo = mix(uBase, uColor2, t);
            height = t;
            hasHeight = true;
        }
    } else if (uMatKind == 1) {
        float hgt = (vWorld.y - uObjYRange.x) / max(uObjYRange.y - uObjYRange.x, 1e-3);
        float jitter = (fbm3(vWorld * 0.35, 4) - 0.5) * 0.12;
        float t = hgt + jitter;
        float slope = 1.0 - clamp(N.y, 0.0, 1.0);
        float b = max(uTLevels.w, 0.005);
        vec3 col = uTGrass;
        col = mix(col, uTDirt, smoothstep(uTLevels.x - b, uTLevels.x + b, t));
        col = mix(col, uTRock, smoothstep(uTLevels.y - b, uTLevels.y + b, t));
        col = mix(col, uTRock, smoothstep(uTSlope - 0.12, uTSlope + 0.12, slope + jitter));
        float snow = smoothstep(uTLevels.z - b, uTLevels.z + b, t) * (1.0 - smoothstep(0.45, 0.75, slope));
        col = mix(col, uTSnow, snow);
        float px = length(fwidth(vWorld));
        float d1 = mix(0.5, vnoise3(vWorld * 2.3), 1.0 - smoothstep(0.15, 0.6, px * 2.3));
        float d2 = mix(0.5, vnoise3(vWorld * 7.1), 1.0 - smoothstep(0.15, 0.6, px * 7.1));
        float detail = d1 * 0.5 + d2 * 0.5;
        col *= 0.82 + 0.36 * detail;
        albedo = col;
        rough = mix(0.92, 0.55, snow);
        height = fbm3(vWorld * 1.7, 4) * (1.0 - smoothstep(0.1, 0.5, px * 6.0));
        hasHeight = true;
    }

    // ---------------- normal perturbation
    if (uMatKind == 1) {
        N = bumpNormal(N, vWorld, height, 0.35);
    } else if (uMatKind == 0 && uBump > 0.0 && hasHeight) {
        N = bumpNormal(N, vWorld, height, uBump * 0.5 / max(uTexScale, 0.05));
    }
    if (uMatKind == 0 && uHasNormalMap == 1) {
        vec3 nm = triplanarNormal(uNormalMap, tp, tn, uNormalStrength);
        if (uWorldMap == 0) nm = normalize(mat3(uNormalMatFix()) * nm);
        N = normalize(nm);
    }

    vec3 color;
    float outAlpha = alpha;
    vec3 F0 = mix(vec3(0.04), albedo, metal);
    float a = max(rough * rough, 0.002);

    if (uMatKind == 2) {
        vec2 p = vWorld.xz * uWaveScale;
        float e = 0.06;
        float h0 = oceanH(p), hx = oceanH(p + vec2(e, 0.0)), hz = oceanH(p + vec2(0.0, e));
        vec3 Nw = normalize(vec3(-(hx - h0) / e * uWaveHeight, 1.0, -(hz - h0) / e * uWaveHeight));
        float wpx = length(fwidth(vWorld)) * uWaveScale;
        float fadeW = 1.0 - smoothstep(0.08, 0.9, wpx);
        Nw = normalize(mix(vec3(0.0, 1.0, 0.0), Nw, 0.3 + 0.7 * fadeW));
        if (N.y > 0.5) N = Nw;
        float ndv = max(dot(N, V), 0.0);
        float fres = 0.02 + 0.98 * pow(1.0 - ndv, 5.0);
        fres = clamp(fres * uReflectivity, 0.0, 1.0);
        vec3 R = reflect(-V, N);
        if (R.y < 0.0) R.y = -R.y;
        vec3 reflCol = skyColor(R, true);
        if (uHasRefl == 1 && uReflectOn == 1) {
            vec2 suv = gl_FragCoord.xy / uViewport + N.xz * 0.025;
            vec4 rc = texture(uReflTex, clamp(suv, 0.001, 0.999));
            reflCol = mix(reflCol, rc.rgb, rc.a);
        }
        vec3 body = mix(uDeep, uShallow, 0.25 + 0.5 * pow(1.0 - ndv, 2.0));
        vec3 diffuseLight = uAmbSky * 0.6;
        vec3 spec = vec3(0.0);
        for (int i = 0; i < MAXL; i++) {
            if (i >= uNumLights) break;
            int type = int(uLPos[i].w + 0.5);
            vec3 L;
            float att = 1.0;
            if (type == 1) L = -uLDir[i];
            else { vec3 d = uLPos[i].xyz - vWorld; float dist = length(d); L = d / dist; att = 1.0 / (dist * dist + 1.0); }
            float ndl = max(dot(N, L), 0.0);
            diffuseLight += uLColor[i] * att * (0.25 + 0.75 * ndl) * 0.35;
            vec3 H = normalize(L + V);
            float shin = mix(80.0, 600.0, fadeW);
            spec += uLColor[i] * att * pow(max(dot(N, H), 0.0), shin) * mix(1.2, 6.0, fadeW);
        }
        color = body * diffuseLight;
        color = mix(color, reflCol, fres) + spec;
        outAlpha = mix(alpha, 1.0, fres);
    } else {
        vec3 Lo = vec3(0.0);
        float NdV = max(dot(N, V), 1e-4);
        for (int i = 0; i < MAXL; i++) {
            if (i >= uNumLights) break;
            int type = int(uLPos[i].w + 0.5);
            vec3 L;
            float att = 1.0;
            if (type == 1) {
                L = -uLDir[i];
            } else {
                vec3 d = uLPos[i].xyz - vWorld;
                float dist = length(d);
                L = d / max(dist, 1e-5);
                att = 1.0 / (dist * dist + 0.01);
                float range = uLParams[i].z;
                if (range > 0.0) {
                    float x = clamp(1.0 - pow(dist / range, 4.0), 0.0, 1.0);
                    att *= x * x;
                }
                if (type == 2) {
                    float cd = dot(-L, uLDir[i]);
                    att *= smoothstep(uLParams[i].x, uLParams[i].y, cd);
                } else if (type == 3) {
                    att *= max(dot(-L, uLDir[i]), 0.0);
                }
            }
            float NdL = dot(N, L);
            if (NdL <= 0.0 || att <= 0.0) continue;
            float sh = 1.0;
            int slot = int(uLParams[i].w + 0.5) - 1;
            if (uShadowsOn == 1 && slot >= 0) sh = shadowFactor(slot, vWorld, N, L);
            vec3 H = normalize(L + V);
            float NdH = max(dot(N, H), 0.0);
            float HdV = max(dot(H, V), 0.0);
            vec3 F = F0 + (1.0 - F0) * pow(1.0 - HdV, 5.0);
            float D = D_GGX(NdH, a);
            float G = G_Smith(NdV, NdL, rough);
            vec3 spec = D * G * F / (4.0 * NdV * NdL + 1e-4);
            vec3 kd = (1.0 - F) * (1.0 - metal);
            Lo += (kd * albedo + spec * PI) * uLColor[i] * NdL * att * sh;
        }
        // ambient: hemisphere diffuse + environment specular
        vec3 amb = mix(uAmbGround, uAmbSky, N.y * 0.5 + 0.5);
        vec3 Fr = F0 + (max(vec3(1.0 - rough), F0) - F0) * pow(1.0 - NdV, 5.0);
        vec3 R = reflect(-V, N);
        vec3 env = mix(uAmbSky, uAmbGround, 0.3);
        if (uReflectOn == 1) {
            vec3 sharp = skyColor(normalize(R), false);
            env = mix(sharp, env, clamp(rough * 1.3, 0.0, 1.0));
        }
        vec3 ambient = (1.0 - Fr) * (1.0 - metal) * albedo * amb + Fr * env * (uReflectOn == 1 ? 1.0 : 0.6);
        color = Lo + ambient;
        // glass-like materials reflect more at grazing angles
        outAlpha = mix(alpha, 1.0, max(max(Fr.r, Fr.g), Fr.b) * (1.0 - alpha));
    }
    color += uEmission;

    if (uFogOn == 1) {
        float h0 = max(uCamPos.y, 0.0), h1 = max(vWorld.y, 0.0);
        float k = max(uFogHeight, 1e-4);
        float avg = (abs(h1 - h0) < 0.01) ? exp(-k * h0) : (exp(-k * h0) - exp(-k * h1)) / (k * (h1 - h0));
        float f = 1.0 - exp(-camDist * uFogDensity * avg);
        vec3 fc = uFogColor + uSunColor * 0.25 * pow(max(dot(-V, uSunDir), 0.0), 8.0);
        color = mix(color, fc, clamp(f, 0.0, 1.0));
    }
    color = mix(color, uTint.rgb, uTint.a);
    if (uOutputLinear == 1) fragColor = vec4(color, outAlpha);
    else fragColor = vec4(displayColor(color), outAlpha);
    fragNormal = vec4(normalize(mat3(uView) * N) * 0.5 + 0.5, 1.0);
}
"""

# normal-map helper: object space -> world (uses the model normal matrix)
MESH_FS = MESH_FS.replace("uniform vec2 uViewport;", "uniform vec2 uViewport;\nuniform mat3 uNormalMatF;\nmat3 uNormalMatFix() { return uNormalMatF; }")

SKY_VS = r"""#version 330 core
out vec2 vNdc;
void main() {
    vec2 p = vec2((gl_VertexID == 1) ? 3.0 : -1.0, (gl_VertexID == 2) ? 3.0 : -1.0);
    vNdc = p;
    gl_Position = vec4(p, 1.0, 1.0);
}
"""

SKY_FS = r"""#version 330 core
""" + COMMON + r"""
in vec2 vNdc;
uniform mat4 uInvVP;
uniform int uOutputLinear;
uniform int uBackgroundMode;   // 0 sky, 1 gradient
uniform vec3 uBgTop;
uniform vec3 uBgBottom;
layout(location = 0) out vec4 fragColor;
layout(location = 1) out vec4 fragNormal;
void main() {
    if (uBackgroundMode == 1) {
        float t = vNdc.y * 0.5 + 0.5;
        fragColor = vec4(mix(uBgBottom, uBgTop, t), 1.0);
        fragNormal = vec4(0.5, 0.5, 1.0, 0.0);
        return;
    }
    vec4 pn = uInvVP * vec4(vNdc, -1.0, 1.0);
    vec4 pf = uInvVP * vec4(vNdc, 1.0, 1.0);
    vec3 d = normalize(pf.xyz / pf.w - pn.xyz / pn.w);
    vec3 c = skyColor(d, true);
    if (uOutputLinear == 1) fragColor = vec4(c, 1.0);
    else fragColor = vec4(displayColor(c), 1.0);
    fragNormal = vec4(0.5, 0.5, 1.0, 0.0);
}
"""

LINE_VS = r"""#version 330 core
layout(location = 0) in vec3 aPos;
layout(location = 1) in vec4 aColor;
uniform mat4 uMVP;
uniform float uPointSize;
out vec4 vColor;
out vec3 vPos;
void main() {
    vColor = aColor;
    vPos = aPos;
    gl_PointSize = uPointSize;
    gl_Position = uMVP * vec4(aPos, 1.0);
}
"""

LINE_FS = r"""#version 330 core
in vec4 vColor;
in vec3 vPos;
uniform vec4 uColorMul;
uniform int uRoundPoints;
uniform vec3 uFadeCenter;
uniform float uFadeDist;
layout(location = 0) out vec4 fragColor;
void main() {
    if (uRoundPoints == 1) {
        vec2 c = gl_PointCoord * 2.0 - 1.0;
        if (dot(c, c) > 1.0) discard;
    }
    vec4 c = vColor * uColorMul;
    if (uFadeDist > 0.0) {
        float d = length(vPos.xz - uFadeCenter.xz);
        c.a *= clamp(1.0 - d / uFadeDist, 0.0, 1.0);
    }
    fragColor = c;
}
"""

SHADOW_VS = r"""#version 330 core
layout(location = 0) in vec3 aPos;
uniform mat4 uMVP;
void main() { gl_Position = uMVP * vec4(aPos, 1.0); }
"""

SHADOW_FS = r"""#version 330 core
void main() { }
"""

FULLSCREEN_VS = r"""#version 330 core
out vec2 vUV;
void main() {
    vec2 p = vec2((gl_VertexID == 1) ? 3.0 : -1.0, (gl_VertexID == 2) ? 3.0 : -1.0);
    vUV = p * 0.5 + 0.5;
    gl_Position = vec4(p, 0.0, 1.0);
}
"""

SSAO_FS = r"""#version 330 core
in vec2 vUV;
uniform sampler2D uDepth;
uniform sampler2D uNormal;
uniform mat4 uProj;
uniform mat4 uInvProj;
uniform float uRadius;
uniform vec3 uKernel[16];
uniform float uSeed;
out vec4 fragColor;
vec3 viewPos(vec2 uv) {
    float d = texture(uDepth, uv).r;
    vec4 p = uInvProj * vec4(uv * 2.0 - 1.0, d * 2.0 - 1.0, 1.0);
    return p.xyz / p.w;
}
float hash(vec2 p) { return fract(sin(dot(p, vec2(12.9898, 78.233)) + uSeed) * 43758.5453); }
void main() {
    float d = texture(uDepth, vUV).r;
    if (d >= 1.0) { fragColor = vec4(1.0); return; }
    vec4 nn = texture(uNormal, vUV);
    if (nn.a < 0.5) { fragColor = vec4(1.0); return; }
    vec3 P = viewPos(vUV);
    vec3 N = normalize(nn.xyz * 2.0 - 1.0);
    float ang = hash(gl_FragCoord.xy) * 6.2831;
    vec3 rv = vec3(cos(ang), sin(ang), 0.0);
    vec3 T = normalize(rv - N * dot(rv, N));
    vec3 B = cross(N, T);
    mat3 TBN = mat3(T, B, N);
    float radius = uRadius;
    float occ = 0.0;
    for (int i = 0; i < 16; i++) {
        vec3 s = P + TBN * uKernel[i] * radius;
        vec4 o = uProj * vec4(s, 1.0);
        o.xy /= o.w;
        vec2 suv = o.xy * 0.5 + 0.5;
        if (suv.x < 0.0 || suv.x > 1.0 || suv.y < 0.0 || suv.y > 1.0) continue;
        float sd = viewPos(suv).z;
        float range = smoothstep(0.0, 1.0, radius / max(abs(P.z - sd), 1e-4));
        occ += (sd >= s.z + 0.02 * radius ? 1.0 : 0.0) * range;
    }
    fragColor = vec4(vec3(1.0 - occ / 16.0), 1.0);
}
"""

COMPOSITE_FS = r"""#version 330 core
in vec2 vUV;
uniform sampler2D uColor;
uniform sampler2D uAO;
uniform int uUseAO;
uniform float uAOStrength;
out vec4 fragColor;
void main() {
    vec4 c = texture(uColor, vUV);
    if (uUseAO == 1) {
        vec2 ts = 1.0 / vec2(textureSize(uAO, 0));
        float ao = 0.0;
        for (int x = -2; x <= 2; x++)
            for (int y = -2; y <= 2; y++)
                ao += texture(uAO, vUV + vec2(x, y) * ts).r;
        ao /= 25.0;
        c.rgb *= mix(1.0, ao, uAOStrength);
    }
    fragColor = vec4(c.rgb, 1.0);
}
"""

OUTLINE_FS = r"""#version 330 core
in vec2 vUV;
uniform sampler2D uMask;
uniform vec4 uColorSel;
uniform vec4 uColorActive;
out vec4 fragColor;
void main() {
    vec2 ts = 1.0 / vec2(textureSize(uMask, 0));
    float c = texture(uMask, vUV).r;
    float mx = 0.0;
    float mn = 1.0;
    for (int x = -2; x <= 2; x++) {
        for (int y = -2; y <= 2; y++) {
            if (abs(x) + abs(y) > 3) continue;
            float s = texture(uMask, vUV + vec2(x, y) * ts).r;
            mx = max(mx, s);
            mn = min(mn, s);
        }
    }
    if (mx - mn < 0.1 || c > 0.1 && mn > 0.1) discard;
    vec4 col = mx > 0.75 ? uColorActive : uColorSel;
    fragColor = col;
}
"""

MASK_FS = r"""#version 330 core
uniform float uMaskValue;
out vec4 fragColor;
void main() { fragColor = vec4(uMaskValue, 0.0, 0.0, 1.0); }
"""
