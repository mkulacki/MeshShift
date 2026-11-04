"""Conversion between trimesh and PyVista representations."""

from __future__ import annotations

import numpy as np
import pyvista as pv
import trimesh


def to_polydata(mesh: trimesh.Trimesh) -> pv.PolyData:
    faces = np.asarray(mesh.faces, dtype=np.int64)
    # VTK cell array layout: [3, i0, i1, i2, 3, ...]
    cells = np.hstack([np.full((len(faces), 1), 3, dtype=np.int64), faces]).ravel()
    return pv.PolyData(np.asarray(mesh.vertices, dtype=float), cells)
