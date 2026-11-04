"""Smooth scan noise while keeping the shape.

Two tools, both moving only vertices *inside* the selected faces (a vertex
also used by an unselected face, or on an open boundary, stays put):

- ``flatten``: project a planar patch onto its fitted plane.
- ``smooth``: bilateral normal filtering (Zheng et al. 2011) followed by the
  vertex update of Sun et al. 2007. Face normals are averaged only with
  neighbours that turn by less than ``sharp_angle_deg``, then the vertices
  are moved to fit the filtered normals. Sharp edges and corners stay sharp
  and, unlike Laplacian smoothing, the surface doesn't shrink.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import trimesh
from scipy.sparse import coo_matrix
from scipy.sparse.csgraph import connected_components

from ..align import Plane, grow_planar_region, plane_from_faces
from ..progress import Progress, ProgressCallback

VERTEX_ITERATIONS = 10
# Planar patch: corners within this many RMS of the plane, faces tilted less.
PATCH_SIGMAS = 4.0
PATCH_MAX_TILT_DEG = 60.0
PATCH_MAX_RMS_GROWTH = 1.5


@dataclass
class EditResult:
    vertices: np.ndarray
    moved: int  # vertices that moved
    max_move: float
    rms_move: float


def movable_vertices(faces: np.ndarray, selected: np.ndarray | None) -> np.ndarray:
    """Vertices whose every face is selected and that aren't on an open
    boundary (boolean mask over the vertices)."""
    n = int(faces.max()) + 1
    if selected is None:
        inside = np.ones(n, bool)
    else:
        chosen = np.zeros(len(faces), bool)
        chosen[selected] = True
        outside = np.zeros(n, bool)
        outside[faces[~chosen].ravel()] = True
        inside = np.zeros(n, bool)
        inside[faces[chosen].ravel()] = True
        inside &= ~outside
    pairs = np.sort(np.concatenate([faces[:, [0, 1]], faces[:, [1, 2]], faces[:, [2, 0]]]),
                    axis=1)
    key = pairs[:, 0] * n + pairs[:, 1]
    unique, count = np.unique(key, return_counts=True)
    boundary = unique[count == 1]
    inside[boundary // n] = False
    inside[boundary % n] = False
    return inside


def _result(old: np.ndarray, new: np.ndarray) -> EditResult:
    move = np.linalg.norm(new - old, axis=1)
    moved = move > 0
    return EditResult(new, int(moved.sum()), float(move.max(initial=0.0)),
                      float(np.sqrt(np.mean(move[moved] ** 2))) if moved.any() else 0.0)


# ------------------------------------------------------------------ flatten


def flatten(vertices: np.ndarray, faces: np.ndarray, selected: np.ndarray,
            plane: Plane) -> EditResult:
    """Project the inner vertices of ``selected`` faces onto ``plane``."""
    V = np.array(vertices, dtype=float)
    move = movable_vertices(np.asarray(faces), selected)
    offset = (V[move] - plane.origin) @ plane.normal
    new = V.copy()
    new[move] -= offset[:, None] * plane.normal
    return _result(V, new)


# ------------------------------------------------------------------- smooth


def smooth(vertices: np.ndarray, faces: np.ndarray, selected: np.ndarray | None = None,
           strength: int = 5, sharp_angle_deg: float = 30.0,
           progress: ProgressCallback | None = None) -> EditResult:
    """Feature-preserving smoothing of the ``selected`` faces (None: all).
    ``strength`` is the number of normal filtering passes."""
    report = Progress(progress)
    V = np.array(vertices, dtype=float)
    F = np.asarray(faces, dtype=np.int64)
    move = movable_vertices(F, selected)
    if not move.any():
        return _result(V, V)
    # Faces around a movable vertex get filtered normals; the rest keep theirs.
    active = move[F].any(axis=1)

    mesh = trimesh.Trimesh(V, F, process=False)
    adjacency = mesh.face_adjacency
    keep = active[adjacency[:, 0]] | active[adjacency[:, 1]]
    i, j = adjacency[keep, 0], adjacency[keep, 1]
    centroids = mesh.triangles_center
    areas = mesh.area_faces
    sigma_c = float(mesh.edges_unique_length.mean())
    spatial = np.exp(-((centroids[i] - centroids[j]) ** 2).sum(axis=1) / (2 * sigma_c ** 2))

    cos_sharp = np.cos(np.radians(sharp_angle_deg))
    sigma_n = np.sin(np.radians(sharp_angle_deg) / 2)  # half the chord at the sharp angle
    normals = np.array(mesh.face_normals)
    original = normals.copy()
    steps = strength + VERTEX_ITERATIONS
    for step in range(strength):
        report(step / steps, "Filtering normals")
        ni, nj = normals[i], normals[j]
        cos = (ni * nj).sum(axis=1)
        chord2 = np.maximum(2.0 - 2.0 * cos, 0.0)
        weight = spatial * np.exp(-chord2 / (2 * sigma_n ** 2)) * (cos >= cos_sharp)
        total = normals * areas[:, None]  # each face counts itself
        for src, dst in ((j, i), (i, j)):
            w = weight * areas[src]
            for axis in range(3):
                total[:, axis] += np.bincount(dst, w * normals[src, axis], minlength=len(F))
        length = np.linalg.norm(total, axis=1)
        good = length > 0
        filtered = np.where(good[:, None], total / np.maximum(length, 1e-300)[:, None], normals)
        normals = np.where(active[:, None], filtered, original)

    # Move the vertices to fit the filtered normals (Sun et al.).
    corner_face = np.repeat(np.arange(len(F)), 3)
    corner_vertex = F.ravel()
    valence = np.bincount(corner_vertex, minlength=len(V)).astype(float)
    new = V.copy()
    for step in range(VERTEX_ITERATIONS):
        report((strength + step) / steps, "Moving vertices")
        centres = new[F].mean(axis=1)
        n = normals[corner_face]
        push = n * ((centres[corner_face] - new[corner_vertex]) * n).sum(axis=1)[:, None]
        delta = np.stack([np.bincount(corner_vertex, push[:, a], minlength=len(V))
                          for a in range(3)], axis=1)
        new[move] += delta[move] / valence[move, None]
    report(1.0, "Smoothed")
    return _result(V, new)


# ---------------------------------------------------------------- selection


def planar_patch(mesh: trimesh.Trimesh, seeds, angle_tol_deg: float = 10.0
                 ) -> tuple[np.ndarray, Plane]:
    """Faces of the flat area around the clicked ``seeds`` and its plane.

    Grown by normals first, which leaves holes on a noisy scan (faces whose
    noise tilts them past the tolerance), and every hole's rim would stay
    unflattened. So the plane fitted to that grows the patch again, by
    distance: connected faces whose corners all lie within ``PATCH_SIGMAS``
    times the fit's RMS of the plane and that don't face away from it. A
    regrown patch whose fit gets worse (the click wasn't on a plane) is
    dropped for the one grown by normals.
    """
    seeds = np.asarray(seeds, dtype=np.int64)
    region = np.unique(np.concatenate([grow_planar_region(mesh, s, angle_tol_deg)
                                       for s in seeds]))
    plane = plane_from_faces(mesh, region)
    first_rms = plane.rms
    for _ in range(2):
        tol = max(PATCH_SIGMAS * plane.rms, 1e-9 * float(mesh.scale))
        near = np.abs((mesh.vertices - plane.origin) @ plane.normal) <= tol
        ok = near[mesh.faces].all(axis=1)
        ok &= mesh.face_normals @ plane.normal >= np.cos(np.radians(PATCH_MAX_TILT_DEG))
        ok[region] = True
        grown = _connected(mesh, ok, seeds)
        refit = plane_from_faces(mesh, grown)
        if refit.rms > PATCH_MAX_RMS_GROWTH * first_rms:
            break
        region, plane = grown, refit
    return region, plane


def plane_offsets(mesh: trimesh.Trimesh, faces: np.ndarray, plane: Plane) -> np.ndarray:
    """Distance of each vertex of ``faces`` from the plane."""
    used = np.unique(mesh.faces[faces])
    return np.abs((mesh.vertices[used] - plane.origin) @ plane.normal)


def _connected(mesh: trimesh.Trimesh, ok: np.ndarray, seeds: np.ndarray) -> np.ndarray:
    adjacency = mesh.face_adjacency
    keep = ok[adjacency[:, 0]] & ok[adjacency[:, 1]]
    edges = adjacency[keep]
    n = len(mesh.faces)
    graph = coo_matrix((np.ones(len(edges)), (edges[:, 0], edges[:, 1])), shape=(n, n))
    _, labels = connected_components(graph, directed=False)
    return np.nonzero(np.isin(labels, labels[seeds]))[0]


def faces_near(mesh: trimesh.Trimesh, seed_face: int, centre: np.ndarray,
               radius: float) -> np.ndarray:
    """Faces within ``radius`` of ``centre`` (by centroid) that connect to
    ``seed_face`` through such faces: a brush that doesn't jump across gaps."""
    close = np.linalg.norm(mesh.triangles_center - centre, axis=1) <= radius
    close[seed_face] = True
    return _connected(mesh, close, np.array([seed_face]))
