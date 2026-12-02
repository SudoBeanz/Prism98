"""Sky, sun, clouds, fog and ambient light settings."""
from __future__ import annotations

import math
from dataclasses import dataclass, asdict, fields

import numpy as np


@dataclass
class Environment:
    auto_atmosphere: bool = True        # derive sky colours from sun height
    sky_zenith: tuple = (0.22, 0.42, 0.78)
    sky_horizon: tuple = (0.72, 0.82, 0.92)
    ground_color: tuple = (0.32, 0.30, 0.27)
    horizon_offset: float = 0.0         # -0.3 .. 0.3 shifts the horizon line
    sun_enabled: bool = True
    sun_azimuth: float = 135.0          # degrees, 0 = +Z (south), clockwise to +X
    sun_elevation: float = 35.0         # degrees above horizon
    sun_color: tuple = (1.0, 0.96, 0.88)
    sun_intensity: float = 2.6
    sun_size: float = 1.2               # visible disk size in degrees
    sun_shadows: bool = True
    sun_softness: float = 1.0
    clouds_enabled: bool = True
    cloud_cover: float = 0.45
    cloud_scale: float = 1.0
    cloud_softness: float = 0.35
    cloud_color: tuple = (1.0, 1.0, 1.0)
    cloud_seed: float = 1.0
    fog_enabled: bool = True
    fog_density: float = 0.0035
    fog_height: float = 0.08            # falloff with altitude
    fog_color: tuple = (0.75, 0.82, 0.9)
    fog_auto_color: bool = True
    ambient_intensity: float = 0.55
    ambient_color: tuple = (1.0, 1.0, 1.0)
    exposure: float = 1.0

    def to_dict(self):
        return asdict(self)

    @classmethod
    def from_dict(cls, d):
        e = cls()
        names = {f.name for f in fields(cls)}
        for k, v in (d or {}).items():
            if k in names:
                cur = getattr(e, k)
                if isinstance(cur, tuple):
                    v = tuple(float(x) for x in v)
                elif isinstance(cur, bool):
                    v = bool(v)
                elif isinstance(cur, float):
                    v = float(v)
                setattr(e, k, v)
        return e

    def copy(self):
        return Environment.from_dict(self.to_dict())

    # --------------------------------------------------------------- derived
    def sun_direction(self) -> np.ndarray:
        """Unit vector pointing *toward* the sun."""
        az = math.radians(self.sun_azimuth)
        el = math.radians(self.sun_elevation)
        return np.array([math.sin(az) * math.cos(el), math.sin(el), math.cos(az) * math.cos(el)])

    def resolved(self) -> dict:
        """Effective colours (sRGB) after applying automatic atmosphere."""
        zen = np.array(self.sky_zenith, dtype=float)
        hor = np.array(self.sky_horizon, dtype=float)
        sun = np.array(self.sun_color, dtype=float)
        if self.auto_atmosphere:
            e = self.sun_elevation
            day = np.clip((e + 4) / 20.0, 0, 1)          # 0 night .. 1 day
            golden = np.clip(1 - abs(e - 4) / 14.0, 0, 1)  # near the horizon
            zen_day = np.array([0.20, 0.40, 0.80])
            hor_day = np.array([0.70, 0.80, 0.92])
            zen_night = np.array([0.02, 0.03, 0.08])
            hor_night = np.array([0.05, 0.07, 0.14])
            hor_gold = np.array([1.0, 0.58, 0.32])
            zen = zen_night + (zen_day - zen_night) * day
            hor = hor_night + (hor_day - hor_night) * day
            hor = hor + (hor_gold - hor) * golden * 0.85
            zen = zen + (np.array([0.30, 0.35, 0.60]) - zen) * golden * 0.35
            sun_warm = np.array([1.0, 0.55, 0.28])
            sun = np.array([1.0, 0.97, 0.9]) + (sun_warm - np.array([1.0, 0.97, 0.9])) * golden
            sun = sun * max(day, 0.05)
        fog = np.array(self.fog_color, dtype=float)
        if self.fog_auto_color:
            fog = hor * 0.9 + zen * 0.1
        return {
            "zenith": zen, "horizon": hor, "ground": np.array(self.ground_color, dtype=float),
            "sun_color": sun, "fog_color": fog,
        }


SKY_PRESETS = {
    "Clear Day": dict(auto_atmosphere=True, sun_elevation=45, sun_azimuth=140, clouds_enabled=False,
                      fog_enabled=True, fog_density=0.002, sun_intensity=2.6),
    "Fair Weather": dict(auto_atmosphere=True, sun_elevation=35, sun_azimuth=135, clouds_enabled=True,
                         cloud_cover=0.45, fog_enabled=True, fog_density=0.0035),
    "Golden Sunset": dict(auto_atmosphere=True, sun_elevation=4, sun_azimuth=250, clouds_enabled=True,
                          cloud_cover=0.4, fog_enabled=True, fog_density=0.004, sun_intensity=2.2),
    "Overcast": dict(auto_atmosphere=False, sky_zenith=(0.55, 0.58, 0.62), sky_horizon=(0.75, 0.77, 0.8),
                     sun_elevation=50, sun_intensity=0.8, clouds_enabled=True, cloud_cover=0.85,
                     cloud_softness=0.6, fog_enabled=True, fog_density=0.008, ambient_intensity=0.9),
    "Night": dict(auto_atmosphere=True, sun_elevation=-8, clouds_enabled=True, cloud_cover=0.3,
                  fog_enabled=True, fog_density=0.003, ambient_intensity=0.25),
    "Alien World": dict(auto_atmosphere=False, sky_zenith=(0.35, 0.05, 0.35), sky_horizon=(0.95, 0.55, 0.3),
                        sun_color=(1.0, 0.8, 0.6), sun_elevation=15, sun_azimuth=200, clouds_enabled=True,
                        cloud_color=(1.0, 0.75, 0.9), cloud_cover=0.5, fog_enabled=True,
                        fog_auto_color=True, fog_density=0.006, sun_size=4.0),
    "Hazy Valley": dict(auto_atmosphere=True, sun_elevation=22, sun_azimuth=120, clouds_enabled=True,
                        cloud_cover=0.25, fog_enabled=True, fog_density=0.014, fog_height=0.15),
}


def apply_sky_preset(env: Environment, name: str):
    base = Environment()
    for k, v in SKY_PRESETS[name].items():
        setattr(base, k, v)
    # keep exposure; replace everything else
    base.exposure = env.exposure
    for f in fields(Environment):
        setattr(env, f.name, getattr(base, f.name))
