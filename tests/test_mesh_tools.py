import numpy as np
import pytest
import trimesh

from meshshift.core.align import grow_planar_region
from meshshift.core.mesh.decimate import decimate
from meshshift.core.mesh.jobs import distances, reduce_mesh
from meshshift.core.mesh.smooth import faces_near, flatten, movable_vertices, planar_patch, smooth


def fine_box(subdivisions: int = 4) -> trimesh.Trimesh:
    box = trimesh.creation.box(extents=(40, 30, 20))
    for _ in range(subdivisions):
        box = box.subdivide()
    return box


def noisy_box(sigma: float = 0.05, seed: int = 0) -> tuple[trimesh.Trimesh, trimesh.Trimesh]:
    """A finely tessellated box with noise along the normals, and the clean box."""
    clean = fine_box(5)
    rng = np.random.default_rng(seed)
    normals = clean.vertex_normals
    # Vertices on edges and corners get the noise along their averaged normal,
    # which keeps the box's outline recognisable.
    noisy = clean.vertices + normals * rng.normal(0, sigma, len(clean.vertices))[:, None]
    return trimesh.Trimesh(noisy, clean.faces, process=False), clean


def sphere(radius=10.0, subdivisions=5) -> trimesh.Trimesh:
    return trimesh.creation.icosphere(subdivisions=subdivisions, radius=radius)


def open_patch(n: int = 60) -> trimesh.Trimesh:
    """A gently curved, open square sheet."""
    x, y = np.meshgrid(np.linspace(0, 30, n), np.linspace(0, 30, n))
    z = 2.0 * np.sin(x / 10.0) * np.cos(y / 12.0)
    vertices = np.stack([x.ravel(), y.ravel(), z.ravel()], axis=1)
    idx = np.arange(n * n).reshape(n, n)
    a, b, c, d = idx[:-1, :-1].ravel(), idx[:-1, 1:].ravel(), idx[1:, :-1].ravel(), idx[1:, 1:].ravel()
    faces = np.concatenate([np.stack([a, b, d], 1), np.stack([a, d, c], 1)])
    return trimesh.Trimesh(vertices, faces, process=False)


# ---------------------------------------------------------------- decimate


def test_flat_faces_collapse_and_the_box_keeps_its_shape():
    box = fine_box(4)
    result = decimate(box.vertices, box.faces, target_faces=12, max_error=1e-6)
    out = trimesh.Trimesh(result.vertices, result.faces)
    assert len(result.faces) < len(box.faces) / 20
    assert np.allclose(out.bounds, box.bounds, atol=1e-6)
    assert out.is_watertight
    assert out.volume == pytest.approx(box.volume, rel=1e-6)
    assert distances(box.vertices, result.vertices, result.faces).max() < 1e-5


@pytest.mark.parametrize("max_error", [0.01, 0.02, 0.1])
def test_the_error_limit_holds(max_error):
    s = sphere()
    r = reduce_mesh(s.vertices, s.faces, target_faces=100, max_error=max_error)
    assert not r.reached_target
    assert r.deviation.max <= max_error * 1.05
    assert r.back.max <= max_error * 1.05
    assert len(r.faces) < r.faces_before


def test_target_count_without_a_limit():
    s = sphere()
    r = reduce_mesh(s.vertices, s.faces, target_faces=2000)
    assert r.reached_target and 1990 <= len(r.faces) <= 2000
    out = trimesh.Trimesh(r.vertices, r.faces)
    assert out.is_watertight and out.volume == pytest.approx(s.volume, rel=0.01)


def test_target_stops_before_the_limit():
    s = sphere()
    loose = decimate(s.vertices, s.faces, target_faces=8000, max_error=1.0)
    assert loose.reached_target and len(loose.faces) <= 8000


def test_open_boundary_keeps_its_outline():
    sheet = open_patch()
    r = reduce_mesh(sheet.vertices, sheet.faces, max_error=0.02)
    assert len(r.faces) < len(sheet.faces) / 2
    out = trimesh.Trimesh(r.vertices, r.faces, process=False)
    assert np.allclose(out.bounds[:, :2], sheet.bounds[:, :2], atol=1e-3)  # corners stay
    edges = out.edges_sorted
    unique, count = np.unique(edges, axis=0, return_counts=True)
    rim = out.vertices[np.unique(unique[count == 1])]
    # Every remaining rim vertex is still on the sheet's square outline.
    on_side = np.min(np.abs(np.concatenate([rim[:, :2], 30 - rim[:, :2]], axis=1)), axis=1)
    assert on_side.max() < 1e-3
    assert r.deviation.max <= 0.021


def test_needs_a_target_or_a_limit():
    s = sphere(subdivisions=2)
    with pytest.raises(ValueError):
        decimate(s.vertices, s.faces)


# ------------------------------------------------------------------ smooth


def test_rim_and_boundary_vertices_stay():
    sheet = open_patch(10)
    move = movable_vertices(sheet.faces, None)
    assert not move[[0, 9, 90, 99]].any() and move[55]
    some = np.arange(40)
    move = movable_vertices(sheet.faces, some)
    used = np.unique(sheet.faces[some])
    assert move.sum() < len(used) and not move[np.setdiff1d(np.arange(100), used)].any()


def test_smoothing_removes_noise_and_keeps_edges():
    noisy, clean = noisy_box()
    before = distances(noisy.vertices, clean.vertices, clean.faces)
    r = smooth(noisy.vertices, noisy.faces, strength=8, sharp_angle_deg=30)
    after = distances(r.vertices, clean.vertices, clean.faces)
    assert np.sqrt(np.mean(after ** 2)) < 0.5 * np.sqrt(np.mean(before ** 2))
    smoothed = trimesh.Trimesh(r.vertices, noisy.faces, process=False)
    assert smoothed.volume == pytest.approx(clean.volume, rel=0.005)  # no shrinking
    # Faces stay square to the axes, also right next to the edges.
    largest = np.abs(smoothed.face_normals).max(axis=1)
    assert np.percentile(largest, 5) > np.cos(np.radians(5))


def test_smoothing_a_selection_leaves_the_rest():
    noisy, _ = noisy_box()
    top = np.nonzero(noisy.face_normals[:, 2] > 0.9)[0]
    r = smooth(noisy.vertices, noisy.faces, top, strength=4)
    move = movable_vertices(noisy.faces, top)
    assert r.moved > 0
    assert np.array_equal(r.vertices[~move], noisy.vertices[~move])


def test_flatten_projects_the_patch_onto_its_plane():
    noisy, _ = noisy_box()
    seed = int(np.argmax(noisy.triangles_center[:, 2] - np.abs(noisy.triangles_center[:, 0])))
    region, plane = planar_patch(noisy, [seed], angle_tol_deg=10)
    assert abs(plane.normal[2]) > 0.999
    # Growing by distance fills the patch the normals alone leave full of holes.
    by_normals = grow_planar_region(noisy, seed, angle_tol_deg=10)
    assert len(region) > len(by_normals)
    top = np.nonzero(noisy.face_normals[:, 2] > 0.5)[0]
    assert len(region) > 0.95 * len(top) and np.all(noisy.triangles_center[region, 2] > 9)
    r = flatten(noisy.vertices, noisy.faces, region, plane)
    move = movable_vertices(noisy.faces, region)
    offset = (r.vertices[move] - plane.origin) @ plane.normal
    assert np.abs(offset).max() < 1e-9
    assert np.array_equal(r.vertices[~move], noisy.vertices[~move])
    assert r.max_move < 0.5


def test_patch_on_a_curved_surface_stays_small():
    s = sphere(subdivisions=5)
    seed = int(np.argmax(s.triangles_center[:, 2]))
    region, plane = planar_patch(s, [seed], angle_tol_deg=10)
    by_normals = grow_planar_region(s, seed, angle_tol_deg=10)
    assert len(region) <= len(by_normals) * 1.5  # no runaway growth over the dome
    assert plane.rms < 0.1  # the cap the normals allow: 10 degrees of a R10 dome


def test_brush_selects_connected_faces_in_reach():
    s = sphere(subdivisions=3)
    seed = int(np.argmax(s.triangles_center[:, 2]))
    picked = faces_near(s, seed, s.triangles_center[seed], 3.0)
    assert seed in picked
    assert np.linalg.norm(s.triangles_center[picked] - s.triangles_center[seed], axis=1).max() <= 3.0
    assert 10 < len(picked) < len(s.faces) / 4
