"""Mesh alignment: datum plane features and the transforms built from them.

Alignment follows the 3-2-1 scheme used by scan-processing software:
the primary plane fixes one axis direction (3 DOF), the secondary plane fixes
rotation about it (2 DOF) and a tertiary plane fixes the last position (1 DOF).
Any of the planes may be a mid-plane between two parallel faces, which
centres the part on that axis.

All functions are pure NumPy; features are stored in the mesh's original
(file) coordinates and transformed on demand.
"""

from __future__ import annotations

from dataclasses import dataclass, replace

import numpy as np
import trimesh
from scipy.sparse import coo_matrix
from scipy.sparse.csgraph import connected_components

AXES: dict[str, np.ndarray] = {
    "+X": np.array([1.0, 0.0, 0.0]),
    "-X": np.array([-1.0, 0.0, 0.0]),
    "+Y": np.array([0.0, 1.0, 0.0]),
    "-Y": np.array([0.0, -1.0, 0.0]),
    "+Z": np.array([0.0, 0.0, 1.0]),
    "-Z": np.array([0.0, 0.0, -1.0]),
}

_EPS = 1e-9


class AlignError(ValueError):
    """Raised when features do not define a valid alignment."""


# --------------------------------------------------------------------- planes


@dataclass(frozen=True)
class Plane:
    origin: np.ndarray  # point on the plane (centroid of its support)
    normal: np.ndarray  # unit vector
    size: float = 0.0  # extent of the supporting data, for display
    rms: float = 0.0  # RMS distance of the supporting data to the plane
    gap: float | None = None  # mid-planes: distance between the two source planes

    def transformed(self, matrix: np.ndarray) -> Plane:
        origin = matrix[:3, :3] @ self.origin + matrix[:3, 3]
        normal = matrix[:3, :3] @ self.normal
        return replace(self, origin=origin, normal=normal / np.linalg.norm(normal))

    def offset(self) -> float:
        """d in the plane equation n·x = d."""
        return float(self.normal @ self.origin)


def fit_plane(points: np.ndarray, orient_to: np.ndarray | None = None) -> Plane:
    """Least-squares plane through points (SVD).

    ``orient_to`` picks the normal's sign; without it the sign is arbitrary.
    """
    points = np.asarray(points, dtype=float)
    if len(points) < 3:
        raise AlignError("At least 3 points are needed to fit a plane")
    centroid = points.mean(axis=0)
    centered = points - centroid
    _, singular, vt = np.linalg.svd(centered, full_matrices=False)
    if singular[1] < _EPS * max(singular[0], 1.0):
        raise AlignError("Points are collinear; pick points that span an area")
    normal = vt[2]
    if orient_to is not None and normal @ orient_to < 0:
        normal = -normal
    rms = float(singular[2] / np.sqrt(len(points))) if len(singular) > 2 else 0.0
    in_plane = centered - np.outer(centered @ normal, normal)
    size = 2.0 * float(np.max(np.linalg.norm(in_plane, axis=1)))
    return Plane(origin=centroid, normal=normal, size=size, rms=rms)


def plane_from_faces(mesh: trimesh.Trimesh, faces: np.ndarray) -> Plane:
    """Fit a plane to the vertices of a set of faces, oriented with their normals."""
    faces = np.asarray(faces, dtype=np.int64)
    vertices = mesh.vertices[np.unique(mesh.faces[faces])]
    mean_normal = (mesh.face_normals[faces] * mesh.area_faces[faces, None]).sum(axis=0)
    return fit_plane(vertices, orient_to=mean_normal)


def plane_from_points(
    mesh: trimesh.Trimesh, points: np.ndarray, faces: np.ndarray
) -> Plane:
    """Fit a plane to picked surface points; ``faces`` are the faces they lie on
    and only orient the normal."""
    mean_normal = mesh.face_normals[np.asarray(faces, dtype=np.int64)].sum(axis=0)
    return fit_plane(points, orient_to=mean_normal)


def mid_plane(a: Plane, b: Plane, max_angle_deg: float = 10.0) -> Plane:
    """Plane halfway between two (nearly) parallel planes.

    Opposite-facing planes (the two sides of a wall) are handled by flipping
    ``b``; the result takes ``a``'s normal direction.
    """
    nb = b.normal if a.normal @ b.normal >= 0 else -b.normal
    angle = np.degrees(np.arccos(np.clip(a.normal @ nb, -1.0, 1.0)))
    if angle > max_angle_deg:
        raise AlignError(
            f"Planes are {angle:.1f}° apart; a mid-plane needs parallel planes "
            f"(≤ {max_angle_deg:.0f}°)"
        )
    normal = a.normal + nb
    normal /= np.linalg.norm(normal)
    midpoint = (a.origin + b.origin) / 2.0
    gap = abs(float(normal @ (b.origin - a.origin)))
    return Plane(
        origin=midpoint,
        normal=normal,
        size=max(a.size, b.size),
        rms=max(a.rms, b.rms),
        gap=gap,
    )


def mid_plane_from_faces(
    mesh: trimesh.Trimesh, faces_a: np.ndarray, faces_b: np.ndarray,
    max_angle_deg: float = 10.0,
) -> Plane:
    """Mid-plane between the planes fitted to two face sets (e.g. the two
    sides of a wall); the result takes side A's normal direction."""
    return mid_plane(plane_from_faces(mesh, faces_a), plane_from_faces(mesh, faces_b),
                     max_angle_deg)


def nearest_plane(planes: list[Plane], point: np.ndarray) -> int:
    """Index of the plane closest to ``point``."""
    return int(np.argmin([abs(p.normal @ point - p.offset()) for p in planes]))


def grow_planar_region(
    mesh: trimesh.Trimesh, seed_face: int, angle_tol_deg: float = 5.0
) -> np.ndarray:
    """Faces connected to ``seed_face`` whose normals are within the tolerance
    of the local surface normal at the seed.

    The reference normal averages the seed with neighbours facing roughly the
    same way, so a single noisy scan triangle does not skew the selection
    while faces across a sharp edge are ignored.
    """
    normals = mesh.face_normals
    adjacency = mesh.face_adjacency

    touching = np.any(adjacency == seed_face, axis=1)
    ring = np.unique(np.append(adjacency[touching].ravel(), seed_face))
    ring = ring[normals[ring] @ normals[seed_face] >= np.cos(np.radians(30.0))]
    reference = (normals[ring] * mesh.area_faces[ring, None]).sum(axis=0)
    norm = np.linalg.norm(reference)
    reference = reference / norm if norm > _EPS else normals[seed_face]

    ok = normals @ reference >= np.cos(np.radians(angle_tol_deg))
    ok[seed_face] = True
    keep = ok[adjacency[:, 0]] & ok[adjacency[:, 1]]
    edges = adjacency[keep]
    n = len(mesh.faces)
    graph = coo_matrix((np.ones(len(edges)), (edges[:, 0], edges[:, 1])), shape=(n, n))
    _, labels = connected_components(graph, directed=False)
    return np.nonzero(labels == labels[seed_face])[0]


# ----------------------------------------------------------------- features


@dataclass
class PlaneFeature:
    name: str
    kind: str  # "points" | "region" | "mid-plane"
    plane: Plane  # in original mesh coordinates
    points: np.ndarray | None = None  # picked points (points kind)
    faces: np.ndarray | None = None  # supporting faces (region kind, mid-plane from regions)
    color: str = "#5b8cff"
    visible: bool = True

    def describe(self) -> str:
        if self.plane.gap is not None:
            return f"gap {self.plane.gap:.3f}"
        return f"RMS {self.plane.rms:.3f}"


# --------------------------------------------------------------- transforms


def translation(offset) -> np.ndarray:
    m = np.eye(4)
    m[:3, 3] = offset
    return m


def rotation_about_axis(axis, angle_rad: float) -> np.ndarray:
    """3x3 rotation (Rodrigues)."""
    axis = np.asarray(axis, dtype=float)
    axis = axis / np.linalg.norm(axis)
    k = np.array([[0, -axis[2], axis[1]], [axis[2], 0, -axis[0]], [-axis[1], axis[0], 0]])
    return np.eye(3) + np.sin(angle_rad) * k + (1 - np.cos(angle_rad)) * (k @ k)


def rotation_between(src, dst) -> np.ndarray:
    """Smallest 3x3 rotation taking direction ``src`` onto ``dst``."""
    src = np.asarray(src, dtype=float) / np.linalg.norm(src)
    dst = np.asarray(dst, dtype=float) / np.linalg.norm(dst)
    axis = np.cross(src, dst)
    sin = np.linalg.norm(axis)
    cos = float(np.clip(src @ dst, -1.0, 1.0))
    if sin < 1e-12:
        if cos > 0:
            return np.eye(3)
        # Antiparallel: turn 180° about any axis perpendicular to src.
        helper = np.eye(3)[np.argmin(np.abs(src))]
        return rotation_about_axis(np.cross(src, helper), np.pi)
    return rotation_about_axis(axis, np.arctan2(sin, cos))


def rotation_transform(axis: str, angle_deg: float, pivot=(0.0, 0.0, 0.0)) -> np.ndarray:
    """4x4 rotation about a world axis ("X", "Y" or "Z") through ``pivot``."""
    m = np.eye(4)
    m[:3, :3] = rotation_about_axis(AXES["+" + axis.upper()], np.radians(angle_deg))
    pivot = np.asarray(pivot, dtype=float)
    return translation(pivot) @ m @ translation(-pivot)


def center_transform(bounds: np.ndarray) -> np.ndarray:
    """Move the bounding-box center to the origin. ``bounds`` is (2, 3)."""
    return translation(-(bounds[0] + bounds[1]) / 2.0)


def floor_transform(bounds: np.ndarray) -> np.ndarray:
    """Center in X/Y and put the lowest point on Z = 0."""
    center = (bounds[0] + bounds[1]) / 2.0
    return translation((-center[0], -center[1], -bounds[0][2]))


def principal_axes_transform(mesh: trimesh.Trimesh) -> np.ndarray:
    """Rotate the mesh's principal directions onto X (largest spread), Y, Z
    and move its area centroid to the origin.

    Uses area-weighted face centroids, so it also works for open scans.
    """
    weights = mesh.area_faces
    centroids = mesh.triangles_center
    center = np.average(centroids, axis=0, weights=weights)
    centered = centroids - center
    cov = (centered * weights[:, None]).T @ centered / weights.sum()
    eigvals, eigvecs = np.linalg.eigh(cov)
    axes = eigvecs[:, np.argsort(eigvals)[::-1]].T  # rows: new X, Y, Z
    # Resolve the sign ambiguity: point each axis towards the heavier side.
    for i in range(2):
        if np.sum(weights * (centered @ axes[i]) ** 3) < 0:
            axes[i] = -axes[i]
    axes[2] = np.cross(axes[0], axes[1])  # keep a right-handed frame
    m = np.eye(4)
    m[:3, :3] = axes
    return m @ translation(-center)


def _axis_name(axis: str) -> str:
    return axis[-1]


def alignment_transform(
    primary: Plane,
    primary_axis: str,
    secondary: Plane | None = None,
    secondary_axis: str | None = None,
    tertiary: Plane | None = None,
    primary_origin: bool = True,
    secondary_origin: bool = True,
) -> np.ndarray:
    """3-2-1 alignment. Planes must be in the mesh's *current* coordinates.

    * primary normal -> ``primary_axis``
    * secondary normal (projected perpendicular to the primary) -> ``secondary_axis``
    * origin: every plane that sets the origin is made to pass through it;
      axes not constrained by any plane keep their current position.
    """
    a1 = AXES[primary_axis]
    rot = rotation_between(primary.normal, a1)

    if secondary is not None:
        if secondary_axis is None:
            raise AlignError("Choose a target axis for the secondary plane")
        a2 = AXES[secondary_axis]
        if _axis_name(primary_axis) == _axis_name(secondary_axis):
            raise AlignError("Primary and secondary target axes must be different")
        n2 = rot @ secondary.normal
        v = n2 - (n2 @ a1) * a1
        if np.linalg.norm(v) < 0.05:  # within ~3° of the primary normal
            raise AlignError("Secondary plane is parallel to the primary plane")
        v /= np.linalg.norm(v)
        angle = np.arctan2(np.cross(v, a2) @ a1, v @ a2)
        rot = rotation_about_axis(a1, angle) @ rot

    constraints = []
    if primary_origin:
        constraints.append(primary)
    if secondary is not None and secondary_origin:
        constraints.append(secondary)
    if tertiary is not None:
        constraints.append(tertiary)

    m = np.eye(4)
    m[:3, :3] = rot
    if constraints:
        normals = np.array([rot @ p.normal for p in constraints])
        offsets = np.array([(rot @ p.normal) @ (rot @ p.origin) for p in constraints])
        # Minimum-norm origin satisfying n_i · o = d_i: unconstrained
        # directions stay where they are.
        origin, *_ = np.linalg.lstsq(normals, offsets, rcond=None)
        m[:3, 3] = -origin
    return m


def is_rigid(matrix: np.ndarray, tol: float = 1e-6) -> bool:
    r = matrix[:3, :3]
    return bool(np.allclose(r @ r.T, np.eye(3), atol=tol) and np.isclose(np.linalg.det(r), 1.0))
