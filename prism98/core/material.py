"""Material definitions and a small preset library."""
from __future__ import annotations

import uuid
from dataclasses import dataclass, field, asdict, fields

KINDS = {"standard": "Standard Surface", "terrain": "Terrain (elevation bands)", "ocean": "Ocean / Water"}
TEXTURES = {"none": "None (solid colour)", "image": "Image Texture", "noise": "Procedural Noise",
            "checker": "Checker", "marble": "Marble", "rings": "Wood Rings"}


def new_id() -> str:
    return uuid.uuid4().hex[:12]


@dataclass
class Material:
    id: str = field(default_factory=new_id)
    name: str = "Material"
    kind: str = "standard"
    base_color: tuple = (0.8, 0.8, 0.8)          # sRGB 0..1
    roughness: float = 0.5
    metallic: float = 0.0
    opacity: float = 1.0
    emission_color: tuple = (1.0, 1.0, 1.0)
    emission_strength: float = 0.0
    # texturing
    texture: str = "none"
    texture_path: str = ""
    color2: tuple = (0.2, 0.2, 0.2)
    texture_scale: float = 1.0
    texture_offset: tuple = (0.0, 0.0, 0.0)
    texture_rotation: float = 0.0
    world_mapping: bool = False
    noise_detail: int = 5
    bump_strength: float = 0.0
    normal_map_path: str = ""
    normal_strength: float = 1.0
    # terrain bands
    t_grass: tuple = (0.30, 0.45, 0.18)
    t_dirt: tuple = (0.45, 0.36, 0.24)
    t_rock: tuple = (0.42, 0.40, 0.38)
    t_snow: tuple = (0.95, 0.96, 0.98)
    t_dirt_level: float = 0.22
    t_rock_level: float = 0.55
    t_snow_level: float = 0.8
    t_blend: float = 0.06
    t_slope: float = 0.55
    # ocean
    o_shallow: tuple = (0.10, 0.45, 0.50)
    o_deep: tuple = (0.02, 0.10, 0.20)
    o_wave_scale: float = 0.6
    o_wave_height: float = 0.35
    o_reflectivity: float = 1.0

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict) -> "Material":
        m = cls()
        names = {f.name for f in fields(cls)}
        for k, v in d.items():
            if k in names:
                cur = getattr(m, k)
                if isinstance(cur, tuple):
                    v = tuple(float(x) for x in v)
                elif isinstance(cur, bool):
                    v = bool(v)
                elif isinstance(cur, float):
                    v = float(v)
                elif isinstance(cur, int):
                    v = int(v)
                setattr(m, k, v)
        return m

    def copy(self, new_identity: bool = False) -> "Material":
        m = Material.from_dict(self.to_dict())
        if new_identity:
            m.id = new_id()
        return m


def preset_library() -> dict:
    """name -> keyword arguments for Material."""
    return {
        "Clay": dict(base_color=(0.75, 0.72, 0.68), roughness=0.7),
        "Plastic Red": dict(base_color=(0.8, 0.12, 0.1), roughness=0.3),
        "Gold": dict(base_color=(1.0, 0.77, 0.34), metallic=1.0, roughness=0.25),
        "Chrome": dict(base_color=(0.92, 0.92, 0.95), metallic=1.0, roughness=0.05),
        "Copper": dict(base_color=(0.95, 0.6, 0.45), metallic=1.0, roughness=0.3),
        "Glass": dict(base_color=(0.85, 0.95, 1.0), roughness=0.02, opacity=0.25),
        "Marble": dict(base_color=(0.92, 0.9, 0.86), color2=(0.35, 0.35, 0.38), texture="marble",
                       texture_scale=1.0, roughness=0.2),
        "Granite Rock": dict(base_color=(0.5, 0.48, 0.45), color2=(0.25, 0.23, 0.22), texture="noise",
                             texture_scale=3.0, roughness=0.85, bump_strength=0.6),
        "Sandstone": dict(base_color=(0.85, 0.65, 0.42), color2=(0.65, 0.42, 0.25), texture="noise",
                          texture_scale=1.5, roughness=0.9, bump_strength=0.3),
        "Wood": dict(base_color=(0.62, 0.42, 0.24), color2=(0.38, 0.22, 0.11), texture="rings",
                     texture_scale=2.0, roughness=0.6),
        "Checker": dict(base_color=(0.9, 0.9, 0.9), color2=(0.1, 0.1, 0.12), texture="checker",
                        texture_scale=1.0, roughness=0.5),
        "Lava Glow": dict(base_color=(0.15, 0.05, 0.03), color2=(0.05, 0.02, 0.01), texture="noise",
                          emission_color=(1.0, 0.35, 0.05), emission_strength=2.5, roughness=0.8),
        "Alien Crystal": dict(base_color=(0.4, 0.9, 0.8), roughness=0.1, opacity=0.6,
                              emission_color=(0.2, 1.0, 0.8), emission_strength=0.6),
        "Terrain - Alpine": dict(kind="terrain"),
        "Terrain - Desert": dict(kind="terrain", t_grass=(0.80, 0.62, 0.40), t_dirt=(0.72, 0.48, 0.28),
                                 t_rock=(0.55, 0.32, 0.20), t_snow=(0.92, 0.80, 0.62), t_snow_level=0.95),
        "Terrain - Volcanic": dict(kind="terrain", t_grass=(0.18, 0.16, 0.15), t_dirt=(0.28, 0.20, 0.16),
                                   t_rock=(0.12, 0.11, 0.11), t_snow=(0.75, 0.30, 0.10), t_snow_level=0.9),
        "Ocean": dict(kind="ocean", roughness=0.05, opacity=1.0),
        "Tropical Lagoon": dict(kind="ocean", o_shallow=(0.15, 0.75, 0.70), o_deep=(0.02, 0.30, 0.45),
                                o_wave_height=0.2, opacity=0.85),
    }


def make_preset(name: str) -> Material:
    kw = preset_library()[name]
    return Material(name=name, **kw)
