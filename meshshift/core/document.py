"""The mesh currently open in the application."""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from pathlib import Path

import numpy as np
import trimesh

from .align import PlaneFeature
from .io import load_mesh
from .stats import MeshStats, compute_stats
from .units import DEFAULT_UNIT, Unit


# Undo keeps every replaced mesh in memory; scans are large.
MAX_UNDO = 30


@dataclass
class MeshDocument:
    """A loaded mesh plus the user's alignment and edits.

    ``mesh`` is in file coordinates and is never modified in place: an edit
    (reduce, smooth) replaces it with a new mesh via ``replace_mesh``.
    Alignment is a single rigid 4x4 ``transform`` (original -> aligned);
    features are stored in file coordinates too. Undo / redo covers both
    the alignment and mesh edits.
    """

    path: Path
    mesh: trimesh.Trimesh
    base_stats: MeshStats
    # Unit the file's coordinates are expressed in (chosen by the user).
    unit: Unit = DEFAULT_UNIT
    transform: np.ndarray = field(default_factory=lambda: np.eye(4))
    features: list[PlaneFeature] = field(default_factory=list)
    # Edits applied to the mesh in this session (descriptions, oldest first).
    edits: list[str] = field(default_factory=list)
    # Project file this document was loaded from / saved to, if any.
    project_path: Path | None = None
    # True when there are changes not yet saved to a project.
    modified: bool = False
    # Problems found while loading a project (shown to the user).
    load_warnings: list[str] = field(default_factory=list)
    # Undo / redo states: (transform, mesh, its stats, edits).
    _undo: list[tuple] = field(default_factory=list, repr=False)
    _redo: list[tuple] = field(default_factory=list, repr=False)
    # The mesh object that matches the file at ``path``.
    _file_mesh: trimesh.Trimesh | None = field(default=None, repr=False)

    def __post_init__(self):
        self._file_mesh = self.mesh

    @classmethod
    def open(cls, path: str | Path, unit: Unit = DEFAULT_UNIT) -> MeshDocument:
        path = Path(path)
        mesh = load_mesh(path)
        return cls(path=path, mesh=mesh, base_stats=compute_stats(mesh), unit=unit)

    @property
    def name(self) -> str:
        """Display name: the project's when there is one, else the mesh file's."""
        return (self.project_path or self.path).name

    # ------------------------------------------------------------ geometry

    def current_vertices(self) -> np.ndarray:
        return self.mesh.vertices @ self.transform[:3, :3].T + self.transform[:3, 3]

    def current_bounds(self) -> np.ndarray:
        if self.is_identity:
            return np.asarray(self.mesh.bounds, dtype=float)
        v = self.current_vertices()
        return np.array([v.min(axis=0), v.max(axis=0)])

    @property
    def stats(self) -> MeshStats:
        """Stats in aligned coordinates (area/volume are rotation invariant)."""
        if self.is_identity:
            return self.base_stats
        bounds = self.current_bounds()
        return replace(self.base_stats, bounds_min=bounds[0], bounds_max=bounds[1])

    def aligned_mesh(self) -> trimesh.Trimesh:
        return self.mesh.copy().apply_transform(self.transform)

    def to_original(self, point) -> np.ndarray:
        """Map a point from aligned (world) coordinates back to file coordinates."""
        inv = np.linalg.inv(self.transform)
        return inv[:3, :3] @ np.asarray(point, dtype=float) + inv[:3, 3]

    # ----------------------------------------------------------- transform

    @property
    def is_identity(self) -> bool:
        return bool(np.allclose(self.transform, np.eye(4)))

    def apply(self, matrix: np.ndarray) -> None:
        """Compose a world-space transform on top of the current alignment."""
        self.set_transform(np.asarray(matrix, dtype=float) @ self.transform)

    def set_transform(self, matrix: np.ndarray) -> None:
        self._push_undo()
        self.transform = np.asarray(matrix, dtype=float).copy()
        self.modified = True

    def reset_transform(self) -> None:
        if not self.is_identity:
            self.set_transform(np.eye(4))

    @property
    def can_undo(self) -> bool:
        return bool(self._undo)

    @property
    def can_redo(self) -> bool:
        return bool(self._redo)

    def _state(self) -> tuple:
        return self.transform.copy(), self.mesh, self.base_stats, list(self.edits)

    def _push_undo(self) -> None:
        self._undo.append(self._state())
        del self._undo[:-MAX_UNDO]
        self._redo.clear()

    def _restore(self, state: tuple) -> bool:
        """Returns True when the mesh changed (the viewer must reload it)."""
        transform, mesh, stats, edits = state
        changed = mesh is not self.mesh
        self.transform, self.edits = transform, edits
        if changed:
            self._set_mesh(mesh, stats)
        self.modified = True
        return changed

    def undo(self) -> bool:
        if not self._undo:
            return False
        self._redo.append(self._state())
        return self._restore(self._undo.pop())

    def redo(self) -> bool:
        if not self._redo:
            return False
        self._undo.append(self._state())
        return self._restore(self._redo.pop())

    # --------------------------------------------------------------- edits

    def replace_mesh(self, mesh: trimesh.Trimesh, edit: str,
                     stats: MeshStats | None = None) -> None:
        """Make ``mesh`` (file coordinates) the document's mesh, undoably.
        ``stats`` saves computing them again (slow on a scan)."""
        self._push_undo()
        self.edits = [*self.edits, edit]
        self._set_mesh(mesh, stats)
        self.modified = True

    def _set_mesh(self, mesh: trimesh.Trimesh, stats: MeshStats | None = None) -> None:
        self.mesh = mesh
        self.base_stats = stats if stats is not None else compute_stats(mesh)
        # Face indices of region planes no longer match; the planes stay valid.
        for feature in self.features:
            feature.faces = None

    @property
    def is_edited(self) -> bool:
        """The mesh differs from the file at ``path``."""
        return self.mesh is not self._file_mesh

    def mesh_saved_as(self, path: Path) -> None:
        """The current mesh was written to ``path``, which now backs the document."""
        self.path = Path(path)
        self._file_mesh = self.mesh

    # ------------------------------------------------------------ features

    def add_feature(self, feature: PlaneFeature) -> None:
        if self.feature_named(feature.name) is not None:
            raise ValueError(f"A feature named '{feature.name}' already exists")
        self.features.append(feature)
        self.modified = True

    def remove_feature(self, feature: PlaneFeature) -> None:
        self.features.remove(feature)
        self.modified = True

    def rename_feature(self, feature: PlaneFeature, name: str) -> None:
        name = name.strip()
        if not name:
            raise ValueError("Name cannot be empty")
        other = self.feature_named(name)
        if other is not None and other is not feature:
            raise ValueError(f"A feature named '{name}' already exists")
        if name != feature.name:
            feature.name = name
            self.modified = True

    def set_feature_visible(self, feature: PlaneFeature, visible: bool) -> None:
        if feature.visible != visible:
            feature.visible = visible
            self.modified = True

    def feature_named(self, name: str) -> PlaneFeature | None:
        for f in self.features:
            if f.name == name:
                return f
        return None

    def next_feature_name(self, prefix: str = "Plane") -> str:
        """Next number after the highest existing "<prefix> N" (freed names
        of renamed planes are not reused, which would be confusing)."""
        highest = 0
        for f in self.features:
            head, _, number = f.name.rpartition(" ")
            if head == prefix and number.isdigit():
                highest = max(highest, int(number))
        return f"{prefix} {highest + 1}"
