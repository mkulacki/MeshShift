"""Geometric and topological summary of a mesh."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import trimesh


@dataclass(frozen=True)
class MeshStats:
    triangles: int
    vertices: int
    bounds_min: np.ndarray
    bounds_max: np.ndarray
    surface_area: float
    volume: float | None  # only meaningful for closed meshes
    watertight: bool
    winding_consistent: bool
    bodies: int

    @property
    def size(self) -> np.ndarray:
        return self.bounds_max - self.bounds_min

    @property
    def center(self) -> np.ndarray:
        return (self.bounds_max + self.bounds_min) / 2.0


def compute_stats(mesh: trimesh.Trimesh) -> MeshStats:
    watertight = bool(mesh.is_watertight)
    bounds = np.asarray(mesh.bounds, dtype=float)
    return MeshStats(
        triangles=len(mesh.faces),
        vertices=len(mesh.vertices),
        bounds_min=bounds[0],
        bounds_max=bounds[1],
        surface_area=float(mesh.area),
        volume=abs(float(mesh.volume)) if watertight else None,
        watertight=watertight,
        winding_consistent=bool(mesh.is_winding_consistent),
        bodies=int(mesh.body_count),
    )
