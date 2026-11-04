import numpy as np
import pytest
import trimesh

from meshshift.core.convert import to_polydata
from meshshift.core.document import MeshDocument
from meshshift.core.io import MeshLoadError, file_dialog_filter, is_supported, load_mesh
from meshshift.core.stats import compute_stats


@pytest.fixture
def box():
    return trimesh.creation.box(extents=(10.0, 20.0, 30.0))


@pytest.mark.parametrize("file_type", ["stl", "stl_ascii"])
def test_load_stl_binary_and_ascii(tmp_path, box, file_type):
    path = tmp_path / "box.stl"
    box.export(path, file_type=file_type)

    mesh = load_mesh(path)

    assert len(mesh.faces) == 12
    # STL stores 36 corner vertices; loading must merge them back to 8.
    assert len(mesh.vertices) == 8
    np.testing.assert_allclose(mesh.extents, (10, 20, 30))


def test_stats_closed_box(box):
    s = compute_stats(box)
    assert s.triangles == 12
    assert s.watertight and s.winding_consistent
    assert s.bodies == 1
    assert s.volume == pytest.approx(6000.0)
    assert s.surface_area == pytest.approx(2 * (200 + 300 + 600))
    np.testing.assert_allclose(s.size, (10, 20, 30))
    np.testing.assert_allclose(s.center, (0, 0, 0), atol=1e-12)


def test_stats_open_mesh_has_no_volume(box):
    open_mesh = box.copy()
    open_mesh.update_faces(np.arange(len(open_mesh.faces)) != 0)
    s = compute_stats(open_mesh)
    assert not s.watertight
    assert s.volume is None


def test_document_open(tmp_path, box):
    path = tmp_path / "part.stl"
    box.export(path)
    doc = MeshDocument.open(path)
    assert doc.name == "part.stl"
    assert doc.stats.triangles == 12
    np.testing.assert_array_equal(doc.transform, np.eye(4))


def test_to_polydata(box):
    pd = to_polydata(box)
    assert pd.n_points == 8
    assert pd.n_cells == 12
    assert pd.is_all_triangles


def test_missing_file(tmp_path):
    with pytest.raises(MeshLoadError, match="not found"):
        load_mesh(tmp_path / "nope.stl")


def test_unsupported_extension(tmp_path):
    path = tmp_path / "a.xyz"
    path.write_text("1 2 3")
    with pytest.raises(MeshLoadError, match="Unsupported"):
        load_mesh(path)


def test_garbage_stl(tmp_path):
    path = tmp_path / "bad.stl"
    path.write_bytes(b"\x00\x01garbage")
    with pytest.raises(MeshLoadError):
        load_mesh(path)


def test_format_helpers():
    assert is_supported("A.STL")
    assert not is_supported("a.obj")
    assert "*.stl" in file_dialog_filter()
