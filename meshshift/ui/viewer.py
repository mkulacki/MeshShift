"""3D viewport."""

from __future__ import annotations

import time
from enum import Enum
from typing import Callable

import numpy as np
import pyvista as pv
from PySide6.QtCore import Qt, QTimer
from pyvistaqt import QtInteractor
from vtkmodules.vtkCommonDataModel import vtkStaticCellLocator
from vtkmodules.vtkRenderingCore import vtkCellPicker

from ..core.align import Plane
from . import theme
from .view_cube import ViewCube, view_up

MESH_COLOR = "#c3cbd8"
EDGE_COLOR = "#20242c"
CLICK_TOLERANCE_PX = 4
ISOMETRIC = (1, -1, 1)  # front, right and top in view
VIEW_ANIMATION_S = 0.25

# Called with (face index, picked point in world coordinates).
PickCallback = Callable[[int, np.ndarray], None]


class DisplayMode(Enum):
    SURFACE = "Surface"
    SURFACE_EDGES = "Surface + edges"
    WIREFRAME = "Wireframe"


class MeshViewer(QtInteractor):
    """PyVista viewport showing a single mesh plus helpers and overlays.

    The mesh polydata stays in file coordinates; the document's alignment is
    applied as the actor's user matrix, and so is every overlay (features,
    picked points) because those are stored in file coordinates too.
    """

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAcceptDrops(False)  # let the main window handle drops

        self._polydata: pv.PolyData | None = None
        self._mesh_actor = None
        self._matrix = np.eye(4)
        self._bounds: np.ndarray | None = None  # tight, in world coordinates
        self._helper_actors: list = []
        self._overlays: dict[str, list] = {}
        self._display_mode = DisplayMode.SURFACE
        self._show_bbox = False
        self._show_grid = False
        self._show_origin = True

        self._pick_callback: PickCallback | None = None
        self._press_pos: tuple[int, int] | None = None
        self._picker = vtkCellPicker()
        self._picker.SetTolerance(0.0005)
        self._picker.PickFromListOn()
        self._locator = None
        self.iren.add_observer("LeftButtonPressEvent", self._on_left_press)
        self.iren.add_observer("LeftButtonReleaseEvent", self._on_left_release)

        self.set_background(theme.VIEWPORT_BOTTOM, top=theme.VIEWPORT_TOP)
        self.enable_anti_aliasing("fxaa")
        self.add_axes(
            interactive=False,
            color=theme.TEXT,
            x_color=theme.AXIS_COLORS["X"],
            y_color=theme.AXIS_COLORS["Y"],
            z_color=theme.AXIS_COLORS["Z"],
            line_width=3,
        )
        self._view_cube = ViewCube(self)
        self.iren.add_observer("MouseMoveEvent", self._on_mouse_move)
        self.iren.add_observer("LeaveEvent", self._on_leave)
        self._view_anim = None
        self._view_timer = QTimer(self, interval=15)
        self._view_timer.timeout.connect(self._view_step)

    # ----------------------------------------------------------------- mesh

    @property
    def has_mesh(self) -> bool:
        return self._mesh_actor is not None

    def show_mesh(self, polydata: pv.PolyData, matrix: np.ndarray, bounds: np.ndarray) -> None:
        self.clear_mesh()
        self._add_mesh_actor(polydata)
        self.set_transform(matrix, bounds)
        self.set_view(ISOMETRIC, animate=False)

    def replace_mesh(self, polydata: pv.PolyData, matrix: np.ndarray, bounds: np.ndarray) -> None:
        """Show an edited mesh in place of the current one, keeping the view."""
        camera = self.camera.copy()
        self.clear_mesh()
        self._add_mesh_actor(polydata)
        self.set_transform(matrix, bounds)
        self.camera = camera
        self.render()

    def _add_mesh_actor(self, polydata: pv.PolyData) -> None:
        self._polydata = polydata
        self._mesh_actor = self.add_mesh(
            polydata,
            color=MESH_COLOR,
            edge_color=EDGE_COLOR,
            smooth_shading=True,
            split_sharp_edges=True,
            specular=0.3,
            specular_power=20,
            name="mesh",
            reset_camera=False,
        )
        self._picker.InitializePickList()
        self._picker.AddPickList(self._mesh_actor)
        # Without a locator every pick tests all triangles (slow on scans).
        self._picker.RemoveAllLocators()
        self._locator = vtkStaticCellLocator()
        self._locator.SetDataSet(polydata)
        self._locator.BuildLocator()
        self._picker.AddLocator(self._locator)
        self._apply_display_mode()

    def clear_mesh(self) -> None:
        self.clear_overlays()
        if self._mesh_actor is not None:
            self.remove_actor(self._mesh_actor)
            self._mesh_actor = None
        self._picker.InitializePickList()
        self._picker.RemoveAllLocators()
        self._locator = None
        self._polydata = None
        self._bounds = None
        self._update_helpers()

    def set_transform(self, matrix: np.ndarray, bounds: np.ndarray) -> None:
        """Show the mesh (and overlays) with the given alignment."""
        self._matrix = np.asarray(matrix, dtype=float).copy()
        self._bounds = np.asarray(bounds, dtype=float)
        if self._mesh_actor is not None:
            self._mesh_actor.user_matrix = self._matrix
        for actors in self._overlays.values():
            for actor in actors:
                actor.user_matrix = self._matrix
        self._update_helpers()

    # -------------------------------------------------------------- picking

    def set_pick_callback(self, callback: PickCallback | None) -> None:
        """Enable surface picking with a plain left click (drags still rotate)."""
        self._pick_callback = callback
        self._update_cursor()

    def _on_left_press(self, *_):
        self._press_pos = self.iren.interactor.GetEventPosition()

    def _on_left_release(self, *_):
        if self._press_pos is None:
            return
        x, y = self.iren.interactor.GetEventPosition()
        px, py = self._press_pos
        self._press_pos = None
        if abs(x - px) > CLICK_TOLERANCE_PX or abs(y - py) > CLICK_TOLERANCE_PX:
            return  # it was a drag (rotate), not a click
        region = self._view_cube.region_at(x, y)
        if region is not None:
            self.set_view(region)
            return
        if self._pick_callback is None or self._mesh_actor is None:
            return
        if self._picker.Pick(x, y, 0, self.renderer) and self._picker.GetCellId() >= 0:
            self._pick_callback(int(self._picker.GetCellId()),
                                np.array(self._picker.GetPickPosition()))

    # ------------------------------------------------------------- overlays

    def _add_overlay_actor(self, name: str, actor) -> None:
        actor.user_matrix = self._matrix
        actor.SetPickable(False)
        self._overlays.setdefault(name, []).append(actor)

    def remove_overlay(self, name: str) -> None:
        for actor in self._overlays.pop(name, []):
            self.remove_actor(actor, render=False)
        self.render()

    def remove_overlays(self, prefix: str = "") -> None:
        for name in [n for n in self._overlays if n.startswith(prefix)]:
            self.remove_overlay(name)

    def clear_overlays(self) -> None:
        self.remove_overlays()

    def show_points(self, name: str, points: np.ndarray, color: str) -> None:
        self.remove_overlay(name)
        if len(points):
            actor = self.add_points(
                np.asarray(points, dtype=float),
                color=color,
                point_size=12,
                render_points_as_spheres=True,
                reset_camera=False,
            )
            self._add_overlay_actor(name, actor)
        self.render()

    def show_region(self, name: str, faces: np.ndarray, color: str) -> None:
        """Highlight a set of mesh faces (file coordinates)."""
        self.remove_overlay(name)
        if self._polydata is not None and len(faces):
            region = self._polydata.extract_cells(np.asarray(faces))
            actor = self.add_mesh(region, color=color, opacity=0.85, reset_camera=False)
            mapper = actor.mapper
            mapper.SetResolveCoincidentTopologyToPolygonOffset()
            mapper.SetRelativeCoincidentTopologyPolygonOffsetParameters(-2, -2)
            self._add_overlay_actor(name, actor)
        self.render()

    def show_plane(self, name: str, plane: Plane, color: str, highlighted: bool = False) -> None:
        """Draw a datum plane as a translucent square with its normal arrow."""
        self.remove_overlay(name)
        size = plane.size * 1.15 if plane.size > 0 else self._diagonal() * 0.3
        size = max(size, self._diagonal() * 0.05)
        patch = pv.Plane(center=plane.origin, direction=plane.normal, i_size=size, j_size=size)
        fill = self.add_mesh(patch, color=color, opacity=0.45 if highlighted else 0.22,
                             reset_camera=False, lighting=False)
        outline = self.add_mesh(patch.extract_feature_edges(boundary_edges=True,
                                                            feature_edges=False,
                                                            manifold_edges=False),
                                color=color, line_width=3 if highlighted else 1.5,
                                reset_camera=False)
        arrow = self.add_mesh(pv.Arrow(start=plane.origin, direction=plane.normal,
                                       scale=size * 0.35),
                              color=color, reset_camera=False)
        for actor in (fill, outline, arrow):
            self._add_overlay_actor(name, actor)
        self.render()

    def _diagonal(self) -> float:
        if self._polydata is None:
            return 1.0
        return float(self._polydata.length) or 1.0

    # -------------------------------------------------------------- display

    def set_display_mode(self, mode: DisplayMode) -> None:
        self._display_mode = mode
        self._apply_display_mode()

    def _apply_display_mode(self) -> None:
        if self._mesh_actor is None:
            return
        prop = self._mesh_actor.prop
        if self._display_mode is DisplayMode.WIREFRAME:
            prop.style = "wireframe"
            prop.show_edges = False
        else:
            prop.style = "surface"
            prop.show_edges = self._display_mode is DisplayMode.SURFACE_EDGES
        self.render()

    def set_bounding_box_visible(self, visible: bool) -> None:
        self._show_bbox = visible
        self._update_helpers()

    def set_floor_grid_visible(self, visible: bool) -> None:
        self._show_grid = visible
        self._update_helpers()

    def set_world_origin_visible(self, visible: bool) -> None:
        self._show_origin = visible
        self._update_helpers()

    def set_orientation_axes_visible(self, visible: bool) -> None:
        if visible:
            self.show_axes()
        else:
            self.hide_axes()
        self.render()

    def set_parallel_projection(self, enabled: bool) -> None:
        if enabled:
            self.enable_parallel_projection()
        else:
            self.disable_parallel_projection()
        self.render()

    def _update_helpers(self) -> None:
        for actor in self._helper_actors:
            self.remove_actor(actor, render=False)
        self._helper_actors = []

        if self._bounds is not None:
            lo, hi = self._bounds
            if self._show_bbox:
                box = pv.Box(bounds=(lo[0], hi[0], lo[1], hi[1], lo[2], hi[2]))
                self._add_helper(box.outline(), color=theme.WARNING, line_width=1.5)
            if self._show_grid:
                self._add_floor_grid(lo, hi)
            if self._show_origin:
                self._add_world_origin(lo, hi)
        self.render()

    def _add_helper(self, mesh, **kwargs):
        actor = self.add_mesh(mesh, pickable=False, reset_camera=False, **kwargs)
        self._helper_actors.append(actor)
        return actor

    def _add_floor_grid(self, lo, hi):
        extent = max(hi[0] - lo[0], hi[1] - lo[1]) * 1.5 or 1.0
        step = _nice_step(extent / 20)
        cells = max(int(np.ceil(extent / step)), 1)
        # Snap the grid to multiples of the step so lines sit on round coordinates.
        cx = round((lo[0] + hi[0]) / 2 / step) * step
        cy = round((lo[1] + hi[1]) / 2 / step) * step
        plane = pv.Plane(
            center=(cx, cy, lo[2]),
            direction=(0, 0, 1),
            i_size=cells * step,
            j_size=cells * step,
            i_resolution=cells,
            j_resolution=cells,
        )
        self._add_helper(plane, style="wireframe", color=theme.TEXT_MUTED, opacity=0.25)

    def _add_world_origin(self, lo, hi):
        length = float(np.linalg.norm(hi - lo)) * 0.25 or 1.0
        for axis, color in theme.AXIS_COLORS.items():
            direction = np.eye(3)["XYZ".index(axis)]
            self._add_helper(pv.Line((0, 0, 0), direction * length), color=color,
                             line_width=2.5)
        self._add_helper(pv.Sphere(radius=length * 0.03), color=theme.TEXT)

    # ---------------------------------------------------------------- views

    # Standard views, the view cube and the shortcuts all go through set_view.

    def view_isometric(self):
        self.set_view(ISOMETRIC)

    def view_front(self):
        self.set_view((0, -1, 0))

    def view_back(self):
        self.set_view((0, 1, 0))

    def view_right(self):
        self.set_view((1, 0, 0))

    def view_left(self):
        self.set_view((-1, 0, 0))

    def view_top(self):
        self.set_view((0, 0, 1))

    def view_bottom(self):
        self.set_view((0, 0, -1))

    def set_view(self, direction, animate: bool = True) -> None:
        """Look at the part from ``direction`` (part → camera), framed;
        turning there in a short animation."""
        direction = np.asarray(direction, dtype=float)
        start = self._camera_state()
        self.view_vector(direction / np.linalg.norm(direction), view_up(direction),
                         render=False, bounds=self._framed(None))
        end = self._camera_state()
        self._view_timer.stop()
        if not animate or not self.isVisible():
            self.render()
            return
        self._apply_camera(*start)
        self._view_anim = (start, end, time.perf_counter())
        self._view_timer.start()

    def _camera_state(self):
        cam = self.renderer.GetActiveCamera()
        focal = np.array(cam.GetFocalPoint())
        offset = np.array(cam.GetPosition()) - focal
        return focal, offset, np.array(cam.GetViewUp()), cam.GetParallelScale()

    def _apply_camera(self, focal, offset, up, parallel_scale) -> None:
        cam = self.renderer.GetActiveCamera()
        cam.SetFocalPoint(*focal)
        cam.SetPosition(*(focal + offset))
        cam.SetViewUp(*up)
        cam.OrthogonalizeViewUp()
        cam.SetParallelScale(parallel_scale)
        self.renderer.ResetCameraClippingRange()

    def _view_step(self) -> None:
        (f0, o0, u0, s0), (f1, o1, u1, s1), started = self._view_anim
        t = min((time.perf_counter() - started) / VIEW_ANIMATION_S, 1.0)
        if t >= 1.0:
            self._view_timer.stop()
            self._apply_camera(f1, o1, u1, s1)
        else:
            e = t * t * (3 - 2 * t)  # ease in and out
            d0, d1 = np.linalg.norm(o0), np.linalg.norm(o1)
            # Half turns: around the up axis if it stays, else over the top.
            right = np.cross(o0 / d0, u0)
            axis = u0 if np.dot(u0, u1) > 0.5 else right / (np.linalg.norm(right) or 1.0)
            direction = _slerp(o0 / d0, o1 / d1, e, axis)
            up = _slerp(u0, u1, e, axis)
            self._apply_camera(f0 + (f1 - f0) * e, direction * (d0 + (d1 - d0) * e), up,
                               s0 + (s1 - s0) * e)
        self.render()

    # ------------------------------------------------------------ view cube

    def _on_mouse_move(self, *_):
        region = self._view_cube.region_at(*self.iren.interactor.GetEventPosition())
        if self._view_cube.set_hover(region):
            self._update_cursor()
            self.render()

    def _on_leave(self, *_):
        if self._view_cube.set_hover(None):
            self._update_cursor()
            self.render()

    def _update_cursor(self) -> None:
        if self._view_cube._hover is not None:
            self.setCursor(Qt.PointingHandCursor)
        else:
            self.setCursor(Qt.CrossCursor if self._pick_callback else Qt.ArrowCursor)

    def fit(self):
        self.reset_camera()
        self.render()

    # PyVista frames every visible actor, helpers included: a scan far from
    # the world origin ended up a speck next to the origin's axes. Views and
    # resets frame the part instead (helpers keep counting for the clipping
    # range, so the origin stays visible when the camera looks its way).

    def _part_bounds(self):
        if self._bounds is None:
            return None
        lo, hi = self._bounds
        return [float(v) for pair in zip(lo, hi) for v in pair]

    def _framed(self, bounds):
        return bounds if bounds is not None else self._part_bounds()

    def reset_camera(self, render=True, bounds=None):
        super().reset_camera(render=render, bounds=self._framed(bounds))

    def view_xy(self, negative=False, render=True, bounds=None):
        super().view_xy(negative=negative, render=render, bounds=self._framed(bounds))

    def view_xz(self, negative=False, render=True, bounds=None):
        super().view_xz(negative=negative, render=render, bounds=self._framed(bounds))

    def view_yz(self, negative=False, render=True, bounds=None):
        super().view_yz(negative=negative, render=render, bounds=self._framed(bounds))


def _slerp(a: np.ndarray, b: np.ndarray, t: float, axis: np.ndarray) -> np.ndarray:
    """Turn unit vector ``a`` towards ``b``; opposite vectors turn around ``axis``."""
    dot = float(np.clip(np.dot(a, b), -1.0, 1.0))
    if dot > 0.9999:
        v = a + (b - a) * t
    elif dot < -0.9999:
        v = a * np.cos(np.pi * t) + np.cross(axis, a) * np.sin(np.pi * t)
    else:
        theta = np.arccos(dot)
        v = (np.sin((1 - t) * theta) * a + np.sin(t * theta) * b) / np.sin(theta)
    return v / np.linalg.norm(v)


def _nice_step(raw: float) -> float:
    """Round a grid spacing to 1, 2 or 5 times a power of ten."""
    if raw <= 0:
        return 1.0
    magnitude = 10 ** np.floor(np.log10(raw))
    for factor in (1, 2, 5, 10):
        if raw <= factor * magnitude:
            return float(factor * magnitude)
    return float(10 * magnitude)
