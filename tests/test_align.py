import numpy as np
import pytest
import trimesh

from meshshift.core.align import (
    AlignError,
    Plane,
    alignment_transform,
    center_transform,
    fit_plane,
    floor_transform,
    grow_planar_region,
    is_rigid,
    mid_plane,
    mid_plane_from_faces,
    nearest_plane,
    plane_from_faces,
    principal_axes_transform,
    rotation_between,
    rotation_transform,
)
from meshshift.core.document import MeshDocument
from meshshift.core.stats import compute_stats


def random_rotation(seed=0):
    rng = np.random.default_rng(seed)
    q, _ = np.linalg.qr(rng.normal(size=(3, 3)))
    if np.linalg.det(q) < 0:
        q[:, 0] = -q[:, 0]
    m = np.eye(4)
    m[:3, :3] = q
    m[:3, 3] = rng.uniform(-50, 50, 3)
    return m


@pytest.fixture
def box():
    """60 x 40 x 20 block centred at the origin."""
    return trimesh.creation.box(extents=(60.0, 40.0, 20.0))


@pytest.fixture
def tilted_box(box):
    m = random_rotation()
    return box.copy().apply_transform(m), m


def face_plane(mesh, direction):
    """Plane fitted to the box side whose normal is ``direction`` (before tilting)."""
    faces = np.nonzero(mesh.face_normals @ direction > 0.99)[0]
    return plane_from_faces(mesh, faces)


# -------------------------------------------------------------------- fitting


def test_fit_plane_exact():
    pts = np.array([[0, 0, 5], [10, 0, 5], [0, 10, 5], [10, 10, 5.0]])
    p = fit_plane(pts, orient_to=np.array([0, 0, 1.0]))
    np.testing.assert_allclose(p.normal, (0, 0, 1), atol=1e-12)
    assert p.offset() == pytest.approx(5)
    assert p.rms == pytest.approx(0, abs=1e-12)


def test_fit_plane_noisy_and_orientation():
    rng = np.random.default_rng(1)
    pts = np.c_[rng.uniform(0, 100, (500, 2)), rng.normal(0, 0.1, 500)]
    p = fit_plane(pts, orient_to=np.array([0, 0, -1.0]))
    assert p.normal[2] == pytest.approx(-1, abs=1e-3)
    assert p.rms == pytest.approx(0.1, rel=0.2)


def test_fit_plane_rejects_degenerate():
    with pytest.raises(AlignError):
        fit_plane(np.zeros((2, 3)))
    with pytest.raises(AlignError, match="collinear"):
        fit_plane(np.array([[0, 0, 0], [1, 1, 1], [2, 2, 2.0]]))


def test_mid_plane_between_opposite_faces(box):
    top = face_plane(box, np.array([0, 0, 1.0]))
    bottom = face_plane(box, np.array([0, 0, -1.0]))
    mid = mid_plane(top, bottom)
    np.testing.assert_allclose(abs(mid.normal[2]), 1, atol=1e-9)
    assert mid.offset() == pytest.approx(0, abs=1e-9)
    assert mid.gap == pytest.approx(20)


def test_mid_plane_rejects_non_parallel(box):
    with pytest.raises(AlignError, match="parallel"):
        mid_plane(face_plane(box, np.array([0, 0, 1.0])), face_plane(box, np.array([1, 0, 0.0])))


def test_mid_plane_from_regions_of_a_tilted_wall(tilted_box):
    mesh, m = tilted_box
    rot = m[:3, :3]
    faces = [grow_planar_region(mesh, int(np.argmax(mesh.face_normals @ (rot @ d))), 5)
             for d in ([1, 0, 0.0], [-1, 0, 0.0])]
    mid = mid_plane_from_faces(mesh, *faces)
    np.testing.assert_allclose(mid.normal, rot @ [1, 0, 0.0], atol=1e-9)
    np.testing.assert_allclose(mid.normal @ m[:3, 3], mid.offset(), atol=1e-9)  # box centre
    assert mid.gap == pytest.approx(60)
    with pytest.raises(AlignError, match="parallel"):
        mid_plane_from_faces(mesh, faces[0], np.nonzero(mesh.face_normals @ (rot @ [0, 0, 1.0])
                                                        > 0.99)[0])


def test_nearest_plane(box):
    top = face_plane(box, np.array([0, 0, 1.0]))
    bottom = face_plane(box, np.array([0, 0, -1.0]))
    assert nearest_plane([top, bottom], np.array([5, 5, 9.0])) == 0
    assert nearest_plane([top, bottom], np.array([-20, 3, -8.0])) == 1


def test_grow_region_stops_at_edges(box):
    seed = int(np.nonzero(box.face_normals[:, 2] > 0.99)[0][0])
    region = grow_planar_region(box, seed, 5)
    assert len(region) == 2
    assert np.all(box.face_normals[region, 2] > 0.99)


def test_grow_region_on_cylinder_side_respects_tolerance():
    cyl = trimesh.creation.cylinder(radius=10, height=20, sections=72)
    seed = int(np.argmax(cyl.face_normals[:, 0]))
    narrow = grow_planar_region(cyl, seed, 3)
    wide = grow_planar_region(cyl, seed, 30)
    assert 0 < len(narrow) < len(wide)


# ------------------------------------------------------------------ rotations


@pytest.mark.parametrize("dst", [(1, 0, 0), (0, 0, -1), (0.3, -0.2, 0.9)])
def test_rotation_between(dst):
    src = np.array([0.0, 0.0, 1.0])
    r = rotation_between(src, dst)
    np.testing.assert_allclose(r @ src, np.array(dst) / np.linalg.norm(dst), atol=1e-12)
    assert np.linalg.det(r) == pytest.approx(1)


def test_rotation_transform_about_pivot():
    m = rotation_transform("Z", 90, pivot=(10, 0, 0))
    np.testing.assert_allclose(m @ [10, 0, 0, 1], [10, 0, 0, 1], atol=1e-12)
    np.testing.assert_allclose(m @ [11, 0, 0, 1], [10, 1, 0, 1], atol=1e-12)


# ------------------------------------------------------------------ alignment


def test_321_alignment_restores_tilted_box(tilted_box, box):
    mesh, tilt = tilted_box
    rot = tilt[:3, :3]
    bottom = face_plane(mesh, rot @ [0, 0, -1.0])
    side = face_plane(mesh, rot @ [1, 0, 0.0])
    back = face_plane(mesh, rot @ [0, 1, 0.0])

    m = alignment_transform(bottom, "-Z", side, "+X", back)
    assert is_rigid(m)
    aligned = mesh.copy().apply_transform(m)
    # bottom at z=0, +X side at x=0, +Y side at y=0
    np.testing.assert_allclose(aligned.bounds, [[-60, -40, 0], [0, 0, 20]], atol=1e-9)


def test_alignment_with_mid_planes_centres_part(tilted_box):
    mesh, tilt = tilted_box
    rot = tilt[:3, :3]
    mid_z = mid_plane(face_plane(mesh, rot @ [0, 0, 1.0]), face_plane(mesh, rot @ [0, 0, -1.0]))
    mid_x = mid_plane(face_plane(mesh, rot @ [1, 0, 0.0]), face_plane(mesh, rot @ [-1, 0, 0.0]))
    mid_y = mid_plane(face_plane(mesh, rot @ [0, 1, 0.0]), face_plane(mesh, rot @ [0, -1, 0.0]))

    m = alignment_transform(mid_z, "+Z", mid_x, "+X", mid_y)
    aligned = mesh.copy().apply_transform(m)
    np.testing.assert_allclose(aligned.bounds, [[-30, -20, -10], [30, 20, 10]], atol=1e-9)


def test_alignment_without_origin_keeps_position(box):
    shifted = box.copy().apply_translation((5, 6, 7))
    top = face_plane(shifted, np.array([0, 0, 1.0]))
    m = alignment_transform(top, "+Z", primary_origin=False)
    np.testing.assert_allclose(m, np.eye(4), atol=1e-12)


def test_primary_only_moves_only_along_its_axis(box):
    shifted = box.copy().apply_translation((5, 6, 7))
    top = face_plane(shifted, np.array([0, 0, 1.0]))
    aligned = shifted.copy().apply_transform(alignment_transform(top, "+Z"))
    np.testing.assert_allclose(aligned.bounds[1], [35, 26, 0], atol=1e-9)


def test_alignment_errors(box):
    top = face_plane(box, np.array([0, 0, 1.0]))
    bottom = face_plane(box, np.array([0, 0, -1.0]))
    side = face_plane(box, np.array([1, 0, 0.0]))
    with pytest.raises(AlignError, match="parallel"):
        alignment_transform(top, "+Z", bottom, "+X")
    with pytest.raises(AlignError, match="different"):
        alignment_transform(top, "+Z", side, "-Z")


# ------------------------------------------------------------- quick tools


def test_center_and_floor(box):
    shifted = box.copy().apply_translation((5, 6, 7))
    b = np.asarray(shifted.bounds)
    c = shifted.copy().apply_transform(center_transform(b))
    np.testing.assert_allclose(c.bounds, [[-30, -20, -10], [30, 20, 10]], atol=1e-9)
    f = shifted.copy().apply_transform(floor_transform(b))
    np.testing.assert_allclose(f.bounds, [[-30, -20, 0], [30, 20, 20]], atol=1e-9)


def test_principal_axes(tilted_box):
    mesh, _ = tilted_box
    m = principal_axes_transform(mesh)
    assert is_rigid(m)
    aligned = mesh.copy().apply_transform(m)
    np.testing.assert_allclose(aligned.extents, [60, 40, 20], atol=1e-6)
    np.testing.assert_allclose(aligned.bounds.mean(axis=0), 0, atol=1e-6)


# ---------------------------------------------------------------- document


def test_document_undo_redo(box):
    doc = MeshDocument(path=__import__("pathlib").Path("box.stl"), mesh=box,
                       base_stats=compute_stats(box))
    doc.apply(rotation_transform("Z", 90))
    np.testing.assert_allclose(doc.stats.size, [40, 60, 20], atol=1e-9)
    doc.apply(floor_transform(doc.current_bounds()))
    assert doc.current_bounds()[0][2] == pytest.approx(0)
    doc.undo()
    doc.undo()
    assert doc.is_identity and not doc.can_undo and doc.can_redo
    doc.redo()
    np.testing.assert_allclose(doc.stats.size, [40, 60, 20], atol=1e-9)
    # original mesh untouched; aligned copy carries the transform
    np.testing.assert_allclose(box.extents, [60, 40, 20])
    np.testing.assert_allclose(doc.aligned_mesh().extents, [40, 60, 20], atol=1e-9)
    p = np.array([1.0, 2.0, 3.0])
    world = doc.transform[:3, :3] @ p + doc.transform[:3, 3]
    np.testing.assert_allclose(doc.to_original(world), p, atol=1e-12)
    assert doc.next_feature_name() == "Plane 1"
