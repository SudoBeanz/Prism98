"""Orbit camera for the interactive viewport."""
from __future__ import annotations

import math

import numpy as np

from ..core import mathutil as mu

VIEWS = {
    "front": (0.0, 0.0), "back": (180.0, 0.0), "right": (90.0, 0.0), "left": (-90.0, 0.0),
    "top": (0.0, 89.999), "bottom": (0.0, -89.999),
}


class ViewCamera:
    def __init__(self):
        self.target = np.array([0.0, 1.0, 0.0])
        self.distance = 16.0
        self.yaw = 35.0
        self.pitch = 25.0
        self.ortho = False
        self.fov = 45.0
        self.auto_ortho = False
        self.view_name = "User"

    # --------------------------------------------------------------- state
    def to_dict(self):
        return dict(target=self.target.tolist(), distance=self.distance, yaw=self.yaw, pitch=self.pitch,
                    ortho=self.ortho)

    def from_dict(self, d):
        try:
            self.target = np.array(d["target"], dtype=float)
            self.distance = float(d["distance"])
            self.yaw = float(d["yaw"])
            self.pitch = float(d["pitch"])
            self.ortho = bool(d.get("ortho", False))
        except Exception:
            pass

    def direction(self) -> np.ndarray:
        """Unit vector from target to eye."""
        y = math.radians(self.yaw)
        p = math.radians(self.pitch)
        return np.array([math.cos(p) * math.sin(y), math.sin(p), math.cos(p) * math.cos(y)])

    def eye(self) -> np.ndarray:
        return self.target + self.direction() * self.distance

    def view_matrix(self) -> np.ndarray:
        return mu.look_at(self.eye(), self.target, (0, 1, 0))

    def ortho_half_height(self):
        return self.distance * math.tan(math.radians(self.fov) / 2)

    def proj_matrix(self, aspect: float) -> np.ndarray:
        if self.ortho:
            h = self.ortho_half_height()
            return mu.ortho(-h * aspect, h * aspect, -h, h, -max(self.distance * 20, 5000), max(self.distance * 20, 5000))
        near = min(max(self.distance * 0.002, 0.01), 0.5)
        return mu.perspective(self.fov, aspect, near, 20000.0)

    # ----------------------------------------------------------- navigation
    def orbit(self, dx, dy):
        if self.auto_ortho:
            self.ortho = False
            self.auto_ortho = False
        self.yaw -= dx * 0.4
        self.pitch = float(np.clip(self.pitch + dy * 0.4, -89.9, 89.9))
        self.view_name = "User"

    def pan(self, dx, dy, viewport_h):
        h = self.ortho_half_height()
        scale = 2 * h / max(viewport_h, 1)
        v = self.view_matrix()
        right = v[0, :3]
        up = v[1, :3]
        self.target = self.target + (-right * dx + up * dy) * scale

    # ------------------------------------------------------- fly navigation
    def look(self, dx, dy):
        """Turn the camera in place (the eye stays put, the distance is kept)."""
        eye = self.eye()
        self.ortho = False
        self.auto_ortho = False
        self.yaw -= dx
        self.pitch = float(np.clip(self.pitch + dy, -89.0, 89.0))
        self.target = eye - self.direction() * self.distance
        self.view_name = "User"

    def fly_axes(self):
        """Horizontal forward, horizontal right and world up for WASD/QE movement."""
        y = math.radians(self.yaw)
        fwd = np.array([-math.sin(y), 0.0, -math.cos(y)])
        right = np.array([math.cos(y), 0.0, -math.sin(y)])
        return fwd, right, np.array([0.0, 1.0, 0.0])

    def fly_move(self, offset):
        self.target = self.target + np.asarray(offset, dtype=float)
        self.view_name = "User"

    def zoom(self, steps):
        self.distance = float(np.clip(self.distance * (0.88 ** steps), 0.05, 50000))

    def set_view(self, name):
        if name in VIEWS:
            self.yaw, self.pitch = VIEWS[name]
            if not self.ortho:
                self.auto_ortho = True
            self.ortho = True
            self.view_name = name.title()

    def frame(self, center, radius):
        self.target = np.asarray(center, dtype=float)
        radius = max(radius, 0.1)
        self.distance = radius / math.sin(math.radians(self.fov) / 2) * 1.15

    def set_from_pose(self, eye, forward, focus_distance=10.0):
        forward = mu.normalize(forward)
        self.distance = max(float(focus_distance), 0.5)
        self.target = np.asarray(eye, dtype=float) + forward * self.distance
        d = -forward
        self.pitch = math.degrees(math.asin(np.clip(d[1], -1, 1)))
        self.pitch = float(np.clip(self.pitch, -89.9, 89.9))
        self.yaw = math.degrees(math.atan2(d[0], d[2]))
        self.ortho = False
        self.auto_ortho = False
        self.view_name = "User"
