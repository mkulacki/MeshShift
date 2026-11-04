"""View cube in the viewport's top-right corner.

A chamfered cube that turns with the camera: click one of its 6 faces,
12 edges or 8 corners to look at the part from that direction. It lives in
its own renderer on a layer above the scene (not interactive, so a drag on
it still rotates the view). Directions point from the part to the camera;
the axes follow the standard views (Front looks from −Y, Top from +Z).
"""

from __future__ import annotations

import itertools

import numpy as np
import pyvista as pv
from scipy.spatial import ConvexHull
from vtkmodules.vtkRenderingCore import (
    vtkActor,
    vtkCellPicker,
    vtkPolyDataMapper,
    vtkRenderer,
)

from . import theme

LABELS = {
    (0, -1, 0): "FRONT", (0, 1, 0): "BACK",
    (1, 0, 0): "RIGHT", (-1, 0, 0): "LEFT",
    (0, 0, 1): "TOP", (0, 0, -1): "BOTTOM",
}
SIZE_PX = 140  # logical pixels
MARGIN_PX = 12
CHAMFER = 0.14  # of the cube's unit edge

FACE_COLOR = "#3b4352"
BEVEL_COLOR = "#2b313c"
LINE_COLOR = "#6b7486"


def view_up(direction) -> np.ndarray:
    """Screen-up for looking from ``direction``: +Z, except straight from
    above (+Y up) or below (−Y up: the front edge on top, as if the part were
    tipped towards you)."""
    d = np.asarray(direction, dtype=float)
    if abs(d[0]) < 1e-9 and abs(d[1]) < 1e-9:
        return np.array([0.0, 1.0 if d[2] > 0 else -1.0, 0.0])
    return np.array([0.0, 0.0, 1.0])


def _rgb(hex_color: str) -> np.ndarray:
    return np.array([int(hex_color[i:i + 2], 16) for i in (1, 3, 5)], dtype=np.uint8)


def _chamfered_cube() -> tuple[pv.PolyData, np.ndarray]:
    """Triangles of a unit cube with bevelled edges and corners, and each
    triangle's region: the direction (−1/0/1 per axis) it looks along."""
    h = 0.5 - CHAMFER
    points = []
    for signs in itertools.product((-1, 1), repeat=3):
        for axis in range(3):
            p = np.array(signs, dtype=float) * h
            p[axis] = signs[axis] * 0.5
            points.append(p)
    points = np.array(points)
    hull = ConvexHull(points)
    tris = hull.simplices.copy()
    normals = hull.equations[:, :3]
    a, b, c = (points[tris[:, k]] for k in range(3))
    inward = (np.cross(b - a, c - a) * normals).sum(axis=1) < 0
    tris[inward] = tris[inward][:, ::-1]
    regions = np.where(np.abs(normals) > 0.3, np.sign(normals), 0).astype(int)
    mesh = pv.PolyData(points, np.hstack([np.full((len(tris), 1), 3), tris]).ravel())
    return mesh, regions


def _label(text: str, normal: np.ndarray) -> pv.PolyData:
    """Flat text on the face with this ``normal``, upright in its view."""
    mesh = pv.Text3D(text, depth=0.01, height=0.19)
    lo, hi = np.array(mesh.bounds).reshape(3, 2).T
    width = hi[0] - lo[0]
    if width > 0.62:
        mesh.scale(0.62 / width, inplace=True)
    mesh.translate(-np.array(mesh.center), inplace=True)
    up = view_up(normal)
    right = np.cross(up, normal)
    matrix = np.eye(4)
    matrix[:3, :3] = np.column_stack([right, up, normal])
    matrix[:3, 3] = normal * 0.505
    return mesh.transform(matrix, inplace=False)


class ViewCube:
    def __init__(self, plotter):
        self._plotter = plotter
        self._hover: tuple[int, int, int] | None = None
        window = plotter.ren_win
        window.SetNumberOfLayers(max(2, window.GetNumberOfLayers()))
        self.renderer = vtkRenderer()
        self.renderer.SetLayer(1)
        self.renderer.InteractiveOff()
        self.renderer.UseFXAAOn()
        window.AddRenderer(self.renderer)

        self._mesh, self._regions = _chamfered_cube()
        level = np.abs(self._regions).sum(axis=1)
        self._base = np.where((level == 1)[:, None], _rgb(FACE_COLOR), _rgb(BEVEL_COLOR))
        self._mesh.cell_data["colors"] = self._base.copy()
        self._cube = self._actor(self._mesh, scalars=True)
        prop = self._cube.GetProperty()
        prop.SetAmbient(0.45)
        prop.SetDiffuse(0.7)
        lines = self._actor(self._mesh.extract_feature_edges(
            20, boundary_edges=False, non_manifold_edges=False, manifold_edges=False))
        lines.GetProperty().SetColor(*(_rgb(LINE_COLOR) / 255))
        lines.GetProperty().SetLineWidth(1.2)
        labels = pv.merge([_label(text, np.array(d, dtype=float))
                           for d, text in LABELS.items()])
        text = self._actor(labels)
        text.GetProperty().SetColor(*(_rgb(theme.TEXT) / 255))
        text.GetProperty().SetAmbient(0.6)
        for actor in (lines, text):
            actor.PickableOff()

        self._picker = vtkCellPicker()
        self._picker.SetTolerance(0.0)
        self._picker.PickFromListOn()
        self._picker.AddPickList(self._cube)
        plotter.renderer.AddObserver("StartEvent", self._sync)

    def _actor(self, mesh: pv.PolyData, scalars: bool = False) -> vtkActor:
        mapper = vtkPolyDataMapper()
        mapper.SetInputData(mesh)
        if scalars:
            mapper.SetScalarModeToUseCellFieldData()
            mapper.SelectColorArray("colors")
            mapper.SetColorModeToDirectScalars()
            mapper.ScalarVisibilityOn()
        else:
            mapper.ScalarVisibilityOff()
        actor = vtkActor()
        actor.SetMapper(mapper)
        self.renderer.AddActor(actor)
        return actor

    # ------------------------------------------------------------- picking

    def region_at(self, x: int, y: int) -> tuple[int, int, int] | None:
        """The direction under the display position (VTK pixels), if any."""
        if not self.renderer.IsInViewport(x, y):
            return None
        if self._picker.Pick(x, y, 0, self.renderer) and self._picker.GetCellId() >= 0:
            return tuple(int(v) for v in self._regions[self._picker.GetCellId()])
        return None

    def set_hover(self, region: tuple[int, int, int] | None) -> bool:
        """Highlight ``region``; True if that changed anything."""
        if region == self._hover:
            return False
        self._hover = region
        colors = self._base.copy()
        if region is not None:
            colors[(self._regions == region).all(axis=1)] = _rgb(theme.ACCENT)
        self._mesh.cell_data["colors"] = colors
        self._mesh.Modified()
        return True

    # ------------------------------------------------------------- display

    def _sync(self, *_):
        """Before each frame: keep the corner size and follow the camera."""
        width, height = self._plotter.ren_win.GetSize()
        if width <= 0 or height <= 0:
            return
        scale = self._plotter.devicePixelRatioF()
        size, margin = SIZE_PX * scale, MARGIN_PX * scale
        self.renderer.SetViewport(max(0.0, 1 - (size + margin) / width),
                                  max(0.0, 1 - (size + margin) / height),
                                  1 - margin / width, 1 - margin / height)
        main = self._plotter.renderer.GetActiveCamera()
        camera = self.renderer.GetActiveCamera()
        towards = np.array(main.GetPosition()) - np.array(main.GetFocalPoint())
        length = np.linalg.norm(towards)
        if length == 0:
            return
        camera.SetFocalPoint(0, 0, 0)
        camera.SetPosition(*(towards / length * 4))
        camera.SetViewUp(*main.GetViewUp())
        camera.ParallelProjectionOn()
        camera.SetParallelScale(0.95)
        self.renderer.ResetCameraClippingRange()
