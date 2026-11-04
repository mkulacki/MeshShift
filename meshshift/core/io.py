"""Mesh file loading."""

from __future__ import annotations

from pathlib import Path

import trimesh

# Extensions enabled in the UI. trimesh can read more; formats are added here
# once they have been tested.
SUPPORTED_EXTENSIONS: dict[str, str] = {
    ".stl": "STL",
}


class MeshLoadError(Exception):
    """Raised when a file cannot be read as a triangle mesh."""


def is_supported(path: str | Path) -> bool:
    return Path(path).suffix.lower() in SUPPORTED_EXTENSIONS


def file_dialog_filter() -> str:
    patterns = " ".join(f"*{ext}" for ext in SUPPORTED_EXTENSIONS)
    per_format = ";;".join(
        f"{name} files (*{ext})" for ext, name in SUPPORTED_EXTENSIONS.items()
    )
    return f"Mesh files ({patterns});;{per_format};;All files (*)"


def load_mesh(path: str | Path) -> trimesh.Trimesh:
    """Load a mesh file as a single Trimesh.

    Duplicate vertices are merged (STL stores each triangle separately), which
    is required for topology checks such as watertightness.
    """
    path = Path(path)
    if not path.is_file():
        raise MeshLoadError(f"File not found: {path}")
    if not is_supported(path):
        raise MeshLoadError(f"Unsupported file type: {path.suffix or '(none)'}")

    try:
        mesh = trimesh.load_mesh(path, process=True)
    except Exception as exc:  # trimesh raises many exception types
        raise MeshLoadError(f"Could not read {path.name}: {exc}") from exc

    if isinstance(mesh, trimesh.Scene):
        geometries = [g for g in mesh.geometry.values() if isinstance(g, trimesh.Trimesh)]
        if not geometries:
            raise MeshLoadError(f"{path.name} contains no triangle geometry")
        mesh = trimesh.util.concatenate(geometries)

    if not isinstance(mesh, trimesh.Trimesh) or len(mesh.faces) == 0:
        raise MeshLoadError(f"{path.name} contains no triangles")
    return mesh
