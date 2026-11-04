"""Project files: save an alignment session and continue it later.

A project is a small JSON file (``.meshshift``) that *links* to the mesh
instead of embedding it, because scan meshes are often hundreds of MB. It
stores the mesh location (relative to the project, plus the absolute path as
a fallback), a SHA-256 of the mesh file to detect changes, the unit, the
alignment transform and all datum features. An edited mesh (reduced,
smoothed) is first written next to the project as ``<project>_mesh.stl``
and the project links to that file. Settings of the removed CAD tabs in
older projects are ignored.
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import zlib
from pathlib import Path

import numpy as np

from .align import Plane, PlaneFeature
from .document import MeshDocument
from .io import load_mesh
from .stats import compute_stats
from .units import unit_by_key

PROJECT_EXTENSION = ".meshshift"
FORMAT_NAME = "meshshift-project"
FORMAT_VERSION = 1


class ProjectError(Exception):
    """The project file cannot be read."""


class ProjectMeshMissing(ProjectError):
    """The mesh referenced by the project was not found."""

    def __init__(self, project_path: Path, expected: Path):
        self.project_path = project_path
        self.expected = expected
        super().__init__(f"The mesh '{expected.name}' used by this project was not found.\n"
                         f"Expected at: {expected}")


def is_project(path: str | Path) -> bool:
    return Path(path).suffix.lower() == PROJECT_EXTENSION


def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


# --------------------------------------------------------------------- save


def edited_mesh_path(project_path: Path) -> Path:
    return project_path.with_name(f"{project_path.stem}_mesh.stl")


def save_project(doc: MeshDocument, path: str | Path) -> None:
    """Write the document to ``path`` and make it the document's project."""
    path = Path(path).resolve()
    if doc.is_edited:
        mesh_file = edited_mesh_path(path)
        tmp = mesh_file.with_name(mesh_file.name + ".tmp")
        doc.mesh.export(tmp, file_type="stl")
        tmp.replace(mesh_file)
        doc.mesh_saved_as(mesh_file)
    mesh_path = doc.path.resolve()
    try:
        relative = Path(os.path.relpath(mesh_path, path.parent)).as_posix()
    except ValueError:  # different drive on Windows
        relative = None

    data = {
        "format": FORMAT_NAME,
        "version": FORMAT_VERSION,
        "mesh": {
            "relative_path": relative,
            "absolute_path": str(mesh_path),
            "sha256": file_sha256(mesh_path),
        },
        "unit": doc.unit.key,
        "transform": doc.transform.tolist(),
        "features": [_feature_to_json(f) for f in doc.features],
    }
    # Write to a temporary file first so a failed save never corrupts a project.
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(data, indent=2), encoding="utf-8")
    tmp.replace(path)
    doc.project_path = path
    doc.modified = False


def _feature_to_json(f: PlaneFeature) -> dict:
    p = f.plane
    return {
        "name": f.name,
        "kind": f.kind,
        "color": f.color,
        "visible": f.visible,
        "plane": {
            "origin": p.origin.tolist(),
            "normal": p.normal.tolist(),
            "size": p.size,
            "rms": p.rms,
            "gap": p.gap,
        },
        "points": f.points.tolist() if f.points is not None else None,
        "faces": _encode_indices(f.faces) if f.faces is not None else None,
    }


def _encode_indices(indices: np.ndarray) -> str:
    """Region face lists can be large; store them as compressed base64."""
    raw = np.asarray(indices, dtype="<i4").tobytes()
    return base64.b64encode(zlib.compress(raw)).decode("ascii")


def _decode_indices(text: str) -> np.ndarray:
    return np.frombuffer(zlib.decompress(base64.b64decode(text)), dtype="<i4").astype(np.int64)


# --------------------------------------------------------------------- load


def read_project(path: str | Path) -> dict:
    path = Path(path)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise ProjectError(f"File not found: {path}") from None
    except (OSError, ValueError) as exc:
        raise ProjectError(f"{path.name} is not a valid MeshShift project: {exc}") from exc
    if not isinstance(data, dict) or data.get("format") != FORMAT_NAME:
        raise ProjectError(f"{path.name} is not a MeshShift project")
    if data.get("version", 0) > FORMAT_VERSION:
        raise ProjectError(f"{path.name} was saved by a newer MeshShift version")
    return data


def resolve_mesh_path(project_path: Path, data: dict) -> Path:
    """Find the mesh: next to the project (relative path) first, then absolute."""
    mesh = data.get("mesh", {})
    candidates = []
    if mesh.get("relative_path"):
        candidates.append((project_path.parent / mesh["relative_path"]).resolve())
    if mesh.get("absolute_path"):
        candidates.append(Path(mesh["absolute_path"]))
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    raise ProjectMeshMissing(project_path, candidates[0] if candidates else Path("?"))


def load_project(path: str | Path, mesh_path: str | Path | None = None) -> MeshDocument:
    """Open a project. ``mesh_path`` overrides the stored mesh location
    (used when the user locates a moved mesh); the project is then marked
    modified so the new location gets saved."""
    path = Path(path).resolve()
    data = read_project(path)
    resolved = Path(mesh_path) if mesh_path else resolve_mesh_path(path, data)

    mesh = load_mesh(resolved)
    try:
        transform = np.array(data.get("transform", np.eye(4).tolist()), dtype=float)
        if transform.shape != (4, 4):
            raise ValueError("transform must be 4x4")
        features = [_feature_from_json(f, len(mesh.faces)) for f in data.get("features", [])]
    except (KeyError, TypeError, ValueError, zlib.error) as exc:
        raise ProjectError(f"{path.name} is damaged: {exc}") from exc

    doc = MeshDocument(
        path=resolved,
        mesh=mesh,
        base_stats=compute_stats(mesh),
        unit=unit_by_key(data.get("unit")),
        transform=transform,
        features=features,
        project_path=path,
        modified=mesh_path is not None,
    )
    expected_hash = data.get("mesh", {}).get("sha256")
    if expected_hash and file_sha256(resolved) != expected_hash:
        doc.load_warnings.append(
            f"The mesh file '{resolved.name}' changed since the project was saved. "
            "Datum planes keep their saved geometry but may no longer match the surface."
        )
    return doc


def _feature_from_json(d: dict, face_count: int) -> PlaneFeature:
    p = d["plane"]
    normal = np.array(p["normal"], dtype=float)
    plane = Plane(
        origin=np.array(p["origin"], dtype=float),
        normal=normal / np.linalg.norm(normal),
        size=float(p.get("size", 0.0)),
        rms=float(p.get("rms", 0.0)),
        gap=None if p.get("gap") is None else float(p["gap"]),
    )
    faces = _decode_indices(d["faces"]) if d.get("faces") else None
    if faces is not None and len(faces) and faces.max() >= face_count:
        faces = None  # mesh changed; the plane itself is still valid
    feature = PlaneFeature(
        name=str(d["name"]),
        kind=str(d.get("kind", "points")),
        plane=plane,
        points=np.array(d["points"], dtype=float) if d.get("points") is not None else None,
        faces=faces,
    )
    if d.get("color"):
        feature.color = str(d["color"])
    feature.visible = bool(d.get("visible", True))
    return feature
