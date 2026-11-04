import json
import shutil

import numpy as np
import pytest
import trimesh

from meshshift.core.align import PlaneFeature, mid_plane, plane_from_faces, rotation_transform
from meshshift.core.document import MeshDocument
from meshshift.core.project import (
    ProjectError,
    ProjectMeshMissing,
    is_project,
    load_project,
    save_project,
)
from meshshift.core.units import unit_by_key


@pytest.fixture
def doc(tmp_path):
    mesh_dir = tmp_path / "scans"
    mesh_dir.mkdir()
    path = mesh_dir / "block.stl"
    trimesh.creation.box(extents=(60, 40, 20)).export(path)
    d = MeshDocument.open(path, unit_by_key("in"))
    top = np.nonzero(d.mesh.face_normals[:, 2] > 0.99)[0]
    bottom = np.nonzero(d.mesh.face_normals[:, 2] < -0.99)[0]
    d.add_feature(PlaneFeature("Top", "region", plane_from_faces(d.mesh, top), faces=top,
                               color="#ff0000"))
    d.add_feature(PlaneFeature("Bottom", "points", plane_from_faces(d.mesh, bottom),
                               points=np.array([[0, 0, -10], [1, 0, -10], [0, 1, -10.0]]),
                               visible=False))
    d.add_feature(PlaneFeature("Mid", "mid-plane",
                               mid_plane(d.features[0].plane, d.features[1].plane)))
    d.apply(rotation_transform("X", 30))
    return d


def test_round_trip(tmp_path, doc):
    project = tmp_path / "work" / "job.meshshift"
    project.parent.mkdir()
    save_project(doc, project)
    assert not doc.modified and doc.project_path == project.resolve()
    assert doc.name == "job.meshshift"

    loaded = load_project(project)
    assert not loaded.modified and not loaded.load_warnings
    assert loaded.unit.key == "in"
    np.testing.assert_allclose(loaded.transform, doc.transform)
    assert [f.name for f in loaded.features] == ["Top", "Bottom", "Mid"]
    top, bottom, mid = loaded.features
    assert top.color == "#ff0000" and top.visible and not bottom.visible
    np.testing.assert_array_equal(top.faces, doc.features[0].faces)
    np.testing.assert_allclose(bottom.points, doc.features[1].points)
    assert mid.plane.gap == pytest.approx(20)
    np.testing.assert_allclose(mid.plane.normal, doc.features[2].plane.normal)


def test_relative_path_survives_moving_folder(tmp_path, doc):
    project = tmp_path / "job.meshshift"
    save_project(doc, project)
    moved = tmp_path.parent / (tmp_path.name + "_moved")
    shutil.move(str(tmp_path), str(moved))
    loaded = load_project(moved / "job.meshshift")
    assert loaded.path == (moved / "scans" / "block.stl").resolve()


def test_missing_mesh_and_override(tmp_path, doc):
    project = tmp_path / "job.meshshift"
    save_project(doc, project)
    new_location = tmp_path / "elsewhere.stl"
    doc.path.rename(new_location)
    with pytest.raises(ProjectMeshMissing) as info:
        load_project(project)
    assert info.value.expected.name == "block.stl"

    loaded = load_project(project, mesh_path=new_location)
    assert loaded.path == new_location and loaded.modified


def test_changed_mesh_warns(tmp_path, doc):
    project = tmp_path / "job.meshshift"
    save_project(doc, project)
    trimesh.creation.box(extents=(1, 1, 1)).export(doc.path)
    loaded = load_project(project)
    assert any("changed" in w for w in loaded.load_warnings)
    assert loaded.features[0].faces is not None  # 12 faces still in range


@pytest.mark.parametrize("content", ["not json", json.dumps({"format": "other"}),
                                     json.dumps({"format": "meshshift-project", "version": 99})])
def test_invalid_files(tmp_path, content):
    path = tmp_path / "bad.meshshift"
    path.write_text(content)
    with pytest.raises(ProjectError):
        load_project(path)


def test_feature_editing_marks_modified(doc):
    doc.modified = False
    f = doc.features[0]
    doc.rename_feature(f, "  Datum A ")
    assert f.name == "Datum A" and doc.modified
    with pytest.raises(ValueError):
        doc.rename_feature(f, "Bottom")
    with pytest.raises(ValueError):
        doc.rename_feature(f, "   ")
    doc.modified = False
    doc.set_feature_visible(f, False)
    assert doc.modified and not f.visible
    doc.remove_feature(f)
    assert doc.feature_named("Datum A") is None
    assert is_project("x.MESHSHIFT") and not is_project("x.stl")


def test_old_cad_settings_are_ignored(tmp_path, doc):
    project = tmp_path / "job.meshshift"
    save_project(doc, project)
    data = json.loads(project.read_text())
    data["cad"] = {"method": "planar", "angle_tol_deg": 3, "distance_tol": 0.1}
    data["cad_selection"] = {"selected_only": True, "faces": [0, 5]}
    data["cad_edits"] = [{"kind": "merge", "seeds": [1, 2]}]
    project.write_text(json.dumps(data))
    assert len(load_project(project).features) == 3


def test_edited_mesh_is_saved_next_to_the_project(tmp_path, doc):
    original = doc.path
    smaller = trimesh.creation.box(extents=(30, 20, 10))
    doc.replace_mesh(smaller, "Reduced")
    assert doc.is_edited and doc.edits == ["Reduced"]
    assert all(f.faces is None for f in doc.features)  # face indices no longer match

    project = tmp_path / "job.meshshift"
    save_project(doc, project)
    assert doc.path == tmp_path / "job_mesh.stl" and not doc.is_edited
    assert original.exists()  # the scan itself is never overwritten
    loaded = load_project(project)
    assert loaded.path == doc.path
    assert np.allclose(loaded.mesh.bounds, smaller.bounds)
    assert np.allclose(loaded.transform, doc.transform)


def test_undo_restores_mesh_and_transform(doc):
    first = doc.mesh
    transform = doc.transform.copy()
    doc.replace_mesh(trimesh.creation.box(extents=(1, 1, 1)), "Smoothed")
    doc.apply(rotation_transform("Z", 90))
    assert doc.undo() is False  # the rotation: same mesh
    assert np.allclose(doc.transform, transform) and doc.mesh is not first
    assert doc.undo() is True
    assert doc.mesh is first and not doc.is_edited and doc.edits == []
    assert doc.base_stats.triangles == len(first.faces)
    assert doc.redo() is True and doc.edits == ["Smoothed"] and doc.is_edited
