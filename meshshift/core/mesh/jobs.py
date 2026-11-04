"""Mesh edits as worker jobs (``ProcessJob``): plain arrays in, picklable
results out. Each result carries the achieved deviation from the input."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import trimesh

from ..align import Plane
from ..progress import Progress
from ..stats import MeshStats, compute_stats
from .decimate import decimate
from .smooth import flatten, smooth


@dataclass
class Deviation:
    max: float
    p99: float
    rms: float


@dataclass
class ReduceResult:
    vertices: np.ndarray
    faces: np.ndarray
    faces_before: int
    reached_target: bool
    # Original vertices to the reduced surface, and back.
    deviation: Deviation
    back: Deviation
    stats: MeshStats


@dataclass
class SmoothResult:
    vertices: np.ndarray
    moved: int
    max_move: float
    rms_move: float
    stats: MeshStats


def distances(points: np.ndarray, vertices: np.ndarray, faces: np.ndarray) -> np.ndarray:
    """Unsigned distance of each point to the surface (VTK, in C++)."""
    import pyvista as pv

    cells = np.hstack([np.full((len(faces), 1), 3, dtype=np.int64), faces]).ravel()
    surface = pv.PolyData(np.asarray(vertices, dtype=float), cells)
    probe = pv.PolyData(np.asarray(points, dtype=float))
    return np.abs(np.asarray(probe.compute_implicit_distance(surface)["implicit_distance"]))


def _summary(d: np.ndarray) -> Deviation:
    if len(d) == 0:
        return Deviation(0.0, 0.0, 0.0)
    return Deviation(float(d.max()), float(np.percentile(d, 99)), float(np.sqrt(np.mean(d ** 2))))


def reduce_mesh(vertices, faces, target_faces=None, max_error=None, progress=None) -> ReduceResult:
    report = Progress(progress)
    result = decimate(vertices, faces, target_faces, max_error, report.sub(0.0, 0.9))
    report(0.9, "Measuring the deviation")
    there = distances(vertices, result.vertices, result.faces)
    back = distances(result.vertices, vertices, faces)
    report(1.0, "Done")
    return ReduceResult(result.vertices, result.faces, result.faces_before,
                        result.reached_target, _summary(there), _summary(back),
                        _stats(result.vertices, result.faces))


def _stats(vertices, faces) -> MeshStats:
    return compute_stats(trimesh.Trimesh(vertices, faces, process=False))


def smooth_mesh(vertices, faces, selected=None, strength=5, sharp_angle_deg=30.0,
                progress=None) -> SmoothResult:
    r = smooth(vertices, faces, selected, strength, sharp_angle_deg, progress)
    return SmoothResult(r.vertices, r.moved, r.max_move, r.rms_move, _stats(r.vertices, faces))


def flatten_mesh(vertices, faces, selected, origin, normal, progress=None) -> SmoothResult:
    plane = Plane(origin=np.asarray(origin, float), normal=np.asarray(normal, float))
    r = flatten(vertices, faces, selected, plane)
    return SmoothResult(r.vertices, r.moved, r.max_move, r.rms_move, _stats(r.vertices, faces))
