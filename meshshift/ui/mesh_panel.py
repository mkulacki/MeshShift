"""Side panel tab for editing the mesh: reduce the triangle count, flatten a
plane, smooth an area. Each edit runs in a worker process and replaces the
document's mesh (undo with Ctrl+Z)."""

from __future__ import annotations

import numpy as np
import trimesh
from PySide6.QtCore import Qt, QThreadPool, QTimer, Signal
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLayout,
    QProgressBar,
    QPushButton,
    QSlider,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from ..core.align import AlignError
from ..core.document import MeshDocument
from ..core.mesh.jobs import ReduceResult, SmoothResult, flatten_mesh, reduce_mesh, smooth_mesh
from ..core.mesh.smooth import faces_near, plane_offsets, planar_patch
from ..core.process import ProcessJob, prewarm
from . import theme
from .align_panel import _button
from .info_panel import Card
from .viewer import MeshViewer
from .workers import ProcessRunner

SELECTION_COLOR = "#ffd166"
SELECTION = "mesh-selection"
FLATTEN, BRUSH = "flatten", "brush"
TOL_MIN, TOL_MAX = 0.5, 45.0  # normal tolerance, degrees
REGROW_DELAY_MS = 150


def _row(label: str, widget: QWidget, tooltip: str = "") -> QHBoxLayout:
    row = QHBoxLayout()
    key = QLabel(label, objectName="key")
    if tooltip:
        key.setToolTip(tooltip)
        widget.setToolTip(tooltip)
    row.addWidget(key)
    row.addStretch(1)
    row.addWidget(widget)
    return row


class MeshPanel(QWidget):
    mesh_changed = Signal()
    message = Signal(str)

    def __init__(self, viewer: MeshViewer, parent=None):
        super().__init__(parent)
        self.setObjectName("sidePanelContent")
        self.viewer = viewer
        self.doc: MeshDocument | None = None
        self._active = False
        self._runner: ProcessRunner | None = None
        self._job_kind = ""

        self._pick_mode: str | None = None  # FLATTEN | BRUSH while clicking on the mesh
        self._seeds: list[int] = []  # flatten: clicked faces
        self._strokes: list[np.ndarray] = []  # brush: faces of each click
        self._selection = np.empty(0, dtype=np.int64)
        self._selection_faces = None  # the mesh faces the selection indexes
        self._plane = None
        self._plane_offset = 0.0  # largest distance of a selected vertex from the plane

        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 14, 14, 14)
        layout.setSpacing(12)
        layout.setSizeConstraint(QLayout.SetMinimumSize)
        layout.addWidget(self._build_reduce_card())
        layout.addWidget(self._build_smooth_card())
        layout.addWidget(self._build_job_box())
        layout.addStretch(1)

        self._escape = QShortcut(QKeySequence(Qt.Key_Escape), viewer, self.stop_picking,
                                 context=Qt.WindowShortcut)
        self._escape.setEnabled(False)
        self.set_document(None)

    # ================================================================ build

    def _build_reduce_card(self) -> Card:
        card = Card("Reduce triangles")
        hint = QLabel("Collapses edges where the surface allows it. Sharp edges and open "
                      "boundaries are kept; stops at whichever limit comes first.",
                      objectName="muted", wordWrap=True)
        hint.setStyleSheet("font-size: 8.5pt;")
        card.body.addWidget(hint)

        grid = QGridLayout()
        grid.setHorizontalSpacing(8)
        grid.setVerticalSpacing(8)
        self.target_check = QCheckBox("Target")
        self.target_check.setChecked(True)
        self.target_spin = QSpinBox()
        self.target_spin.setRange(1, 99)
        self.target_spin.setValue(25)
        self.target_spin.setSuffix(" %")
        self.target_spin.setToolTip("Share of the current triangles to keep")
        self.target_count = QLabel(objectName="muted")
        self.error_check = QCheckBox("Max deviation")
        self.error_check.setChecked(True)
        self.error_spin = QDoubleSpinBox()
        self.error_spin.setRange(0.0001, 100.0)
        self.error_spin.setDecimals(4)
        self.error_spin.setSingleStep(0.01)
        self.error_spin.setValue(0.02)
        self.error_spin.setToolTip("No original vertex may end up farther than this from the "
                                   "reduced surface. About the scan noise keeps all detail.")
        for spin in (self.target_spin, self.error_spin):
            spin.setFixedWidth(120)
        grid.addWidget(self.target_check, 0, 0)
        grid.addWidget(self.target_spin, 0, 2)
        grid.addWidget(self.error_check, 1, 0)
        grid.addWidget(self.error_spin, 1, 2)
        grid.setColumnStretch(1, 1)
        card.body.addLayout(grid)
        card.body.addWidget(self.target_count)
        self.target_check.toggled.connect(self._update_reduce_controls)
        self.error_check.toggled.connect(self._update_reduce_controls)
        self.target_spin.valueChanged.connect(self._update_reduce_controls)

        self.reduce_btn = _button("Reduce", "mdi6.vector-triangle", object_name="primary")
        self.reduce_btn.clicked.connect(self._reduce)
        card.body.addWidget(self.reduce_btn)
        self.reduce_result = QLabel(objectName="muted", wordWrap=True)
        self.reduce_result.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.reduce_result.hide()
        card.body.addWidget(self.reduce_result)
        return card

    def _build_smooth_card(self) -> Card:
        card = Card("Smooth")
        modes = QHBoxLayout()
        modes.setSpacing(4)
        self.mode_group = QButtonGroup(self)
        for i, (text, tip) in enumerate((
                ("Flatten plane", "Click a flat area: it is fitted with a plane and its noise "
                                  "projected onto it. Its rim stays where it is."),
                ("Smooth area", "Smooth noise but keep sharp edges and the volume: the whole "
                                "mesh or areas painted with a brush."))):
            b = QPushButton(text, objectName="segment", checkable=True, toolTip=tip)
            b.setCursor(Qt.PointingHandCursor)
            self.mode_group.addButton(b, i)
            modes.addWidget(b)
        self.mode_group.button(0).setChecked(True)
        self.mode_group.idClicked.connect(self._on_mode)
        card.body.addLayout(modes)

        self.flatten_page = self._build_flatten_page()
        self.brush_page = self._build_brush_page()
        self.brush_page.hide()
        card.body.addWidget(self.flatten_page)
        card.body.addWidget(self.brush_page)

        self.selection_status = QLabel(objectName="muted", wordWrap=True)
        card.body.addWidget(self.selection_status)
        buttons = QHBoxLayout()
        buttons.setSpacing(6)
        self.pick_btn = _button("Pick", "mdi6.cursor-default-click-outline",
                                "Click on the mesh to select (Esc stops)")
        self.pick_btn.setCheckable(True)
        self.pick_btn.toggled.connect(self._on_pick_toggled)
        self.undo_pick_btn = _button("", "mdi6.undo", "Remove the last click")
        self.undo_pick_btn.clicked.connect(self._undo_click)
        self.clear_btn = _button("", "mdi6.selection-off", "Clear the selection")
        self.clear_btn.clicked.connect(self.clear_selection)
        self.apply_btn = _button("Flatten", "mdi6.check", object_name="primary")
        self.apply_btn.clicked.connect(self._apply_smooth)
        buttons.addWidget(self.pick_btn)
        buttons.addWidget(self.undo_pick_btn)
        buttons.addWidget(self.clear_btn)
        buttons.addWidget(self.apply_btn, 1)
        card.body.addLayout(buttons)
        self.smooth_result = QLabel(objectName="muted", wordWrap=True)
        self.smooth_result.hide()
        card.body.addWidget(self.smooth_result)
        return card

    def _build_flatten_page(self) -> QWidget:
        page = QWidget()
        v = QVBoxLayout(page)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(8)
        tip = ("How far a face may turn from the clicked area and still belong to the "
               "plane. Raise for noisy scans, lower to stop at fillets.")
        key = QLabel("Normal tolerance", objectName="key", toolTip=tip)
        v.addWidget(key)
        self.flat_tol = QDoubleSpinBox(toolTip=tip)
        self.flat_tol.setRange(TOL_MIN, TOL_MAX)
        self.flat_tol.setDecimals(1)
        self.flat_tol.setSingleStep(0.1)
        self.flat_tol.setSuffix(" °")
        self.flat_tol.setFixedWidth(80)
        self.flat_tol.setValue(10)
        # The slider works in tenths of a degree.
        self.flat_slider = QSlider(Qt.Horizontal, toolTip=tip)
        self.flat_slider.setRange(round(TOL_MIN * 10), round(TOL_MAX * 10))
        self.flat_slider.setSingleStep(1)
        self.flat_slider.setPageStep(10)
        self.flat_slider.setValue(round(self.flat_tol.value() * 10))
        self.flat_slider.valueChanged.connect(self._on_tol_slider)
        self.flat_tol.valueChanged.connect(self._on_tol_spin)
        # Regrowing takes a moment on a big scan: wait until the value settles.
        self._regrow_timer = QTimer(self, singleShot=True, interval=REGROW_DELAY_MS)
        self._regrow_timer.timeout.connect(self._regrow)
        row = QHBoxLayout()
        row.setSpacing(8)
        row.addWidget(self.flat_slider, 1)
        row.addWidget(self.flat_tol)
        v.addLayout(row)
        return page

    def _build_brush_page(self) -> QWidget:
        page = QWidget()
        v = QVBoxLayout(page)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(8)
        self.area_combo = QComboBox()
        self.area_combo.addItem("Whole mesh", "all")
        self.area_combo.addItem("Brush", "brush")
        self.area_combo.setStyleSheet("min-width: 110px;")
        self.area_combo.currentIndexChanged.connect(self._on_area_changed)
        v.addLayout(_row("Area", self.area_combo))
        self.radius_spin = QDoubleSpinBox()
        self.radius_spin.setRange(0.01, 10000)
        self.radius_spin.setDecimals(2)
        self.radius_spin.setValue(5.0)
        self.radius_row = _row("Brush radius", self.radius_spin,
                               "Each click selects the connected surface within this distance")
        v.addLayout(self.radius_row)
        self.strength_spin = QSpinBox()
        self.strength_spin.setRange(1, 30)
        self.strength_spin.setValue(5)
        v.addLayout(_row("Strength", self.strength_spin,
                         "Normal filtering passes: more removes coarser noise"))
        self.sharp_spin = QDoubleSpinBox()
        self.sharp_spin.setRange(5, 90)
        self.sharp_spin.setDecimals(0)
        self.sharp_spin.setSuffix(" °")
        self.sharp_spin.setValue(30)
        v.addLayout(_row("Keep edges sharper than", self.sharp_spin,
                         "Faces meeting at more than this angle are never averaged: the "
                         "edge between them stays sharp"))
        return page

    def _build_job_box(self) -> QFrame:
        self.job_box = QFrame(objectName="pickBox")
        v = QVBoxLayout(self.job_box)
        v.setContentsMargins(12, 10, 12, 10)
        v.setSpacing(6)
        self.job_label = QLabel(wordWrap=True)
        row = QHBoxLayout()
        self.job_progress = QProgressBar()
        self.job_progress.setRange(0, 1000)
        self.job_progress.setTextVisible(False)
        cancel = _button("Cancel", "mdi6.close")
        cancel.clicked.connect(self.cancel_job)
        row.addWidget(self.job_progress, 1)
        row.addWidget(cancel)
        v.addWidget(self.job_label)
        v.addLayout(row)
        self.job_box.hide()
        return self.job_box

    # ============================================================ document

    def set_document(self, doc: MeshDocument | None) -> None:
        self.cancel_job()
        self.doc = doc
        self._reset_selection()
        self.reduce_result.hide()
        self.smooth_result.hide()
        self.document_changed()
        if doc is not None:
            prewarm()  # the first edit shouldn't wait for a worker to start

    def document_changed(self) -> None:
        """Unit or mesh changed elsewhere (e.g. undo)."""
        unit = f" {self.doc.unit.symbol}" if self.doc else ""
        self.error_spin.setSuffix(unit)
        self.radius_spin.setSuffix(unit)
        if self.doc is not None and self._selection_stale():
            self._reset_selection()
        self._update_reduce_controls()
        self._update_smooth_controls()

    @property
    def busy(self) -> bool:
        return self._runner is not None

    def set_active(self, active: bool) -> None:
        self._active = active
        if not active:
            self.stop_picking()
        self._draw_selection()

    def _selection_stale(self) -> bool:
        """The mesh's faces changed (reduced, undone): face indices are void."""
        faces = np.asarray(self.doc.mesh.faces)
        return self._selection_faces is not None and not (
            faces is self._selection_faces or np.array_equal(faces, self._selection_faces))

    # ============================================================== reduce

    def _update_reduce_controls(self) -> None:
        busy = self._runner is not None
        enabled = self.doc is not None and not busy
        self.target_spin.setEnabled(self.target_check.isChecked())
        self.error_spin.setEnabled(self.error_check.isChecked())
        if self.doc is not None:
            target = self._target_faces()
            self.target_count.setText(f"Target ≈ {target:,} triangles")
        else:
            self.target_count.setText("")
        self.target_count.setVisible(self.target_check.isChecked())
        any_limit = self.target_check.isChecked() or self.error_check.isChecked()
        self.reduce_btn.setEnabled(enabled and any_limit)
        for w in (self.target_check, self.error_check):
            w.setEnabled(enabled)

    def _target_faces(self) -> int:
        return max(4, int(round(len(self.doc.mesh.faces) * self.target_spin.value() / 100)))

    def _reduce(self) -> None:
        if self.doc is None or self._runner is not None:
            return
        target = self._target_faces() if self.target_check.isChecked() else None
        error = self.error_spin.value() if self.error_check.isChecked() else None
        mesh = self.doc.mesh
        self._start(ProcessJob(reduce_mesh, vertices=np.asarray(mesh.vertices),
                               faces=np.asarray(mesh.faces), target_faces=target,
                               max_error=error), "reduce", "Reducing triangles…")

    def _reduce_done(self, r: ReduceResult) -> None:
        unit = self.doc.unit.symbol
        after = len(r.faces)
        if after >= r.faces_before:
            self.reduce_result.setText("Nothing to reduce within the deviation limit.")
            self.reduce_result.show()
            return
        mesh = trimesh.Trimesh(r.vertices, r.faces, process=False)
        self.doc.replace_mesh(mesh, f"Reduced to {after:,} triangles", r.stats)
        share = 100.0 * (1 - after / r.faces_before)
        stop = "" if r.reached_target else " · stopped by the deviation limit"
        self.reduce_result.setText(
            f"<b>{r.faces_before:,} → {after:,}</b> triangles (−{share:.0f} %){stop}<br>"
            f"Deviation max {r.deviation.max:.4f} · 99 % {r.deviation.p99:.4f} · "
            f"RMS {r.deviation.rms:.4f} {unit}")
        self.reduce_result.show()
        self.mesh_changed.emit()
        self.message.emit(f"Reduced to {after:,} triangles (max deviation "
                          f"{r.deviation.max:.4f} {unit})")

    # ============================================================== smooth

    @property
    def _mode(self) -> str:
        return FLATTEN if self.mode_group.checkedId() == 0 else BRUSH

    def _brush_area(self) -> bool:
        return self.area_combo.currentData() == "brush"

    def _on_mode(self, index: int) -> None:
        self.flatten_page.setVisible(index == 0)
        self.brush_page.setVisible(index == 1)
        self.stop_picking()
        self._reset_selection()
        self.apply_btn.setText("Flatten" if index == 0 else "Smooth")

    def _on_area_changed(self) -> None:
        self.stop_picking()
        self._reset_selection()

    def _on_pick_toggled(self, on: bool) -> None:
        if on and self.doc is not None:
            self._pick_mode = self._mode
            self.viewer.set_pick_callback(self._on_pick)
            self._escape.setEnabled(True)
        else:
            self.stop_picking()
        self._update_smooth_controls()

    def stop_picking(self) -> None:
        self._pick_mode = None
        self.viewer.set_pick_callback(None)
        self._escape.setEnabled(False)
        if self.pick_btn.isChecked():
            self.pick_btn.blockSignals(True)
            self.pick_btn.setChecked(False)
            self.pick_btn.blockSignals(False)
        self._update_smooth_controls()

    def _on_pick(self, face: int, world_point: np.ndarray) -> None:
        if self.doc is None or self._runner is not None:
            return
        self._selection_faces = np.asarray(self.doc.mesh.faces)
        if self._pick_mode == FLATTEN:
            self._seeds.append(face)
            self._regrow()
        else:
            centre = self.doc.to_original(world_point)
            stroke = faces_near(self.doc.mesh, face, centre, self.radius_spin.value())
            self._strokes.append(stroke)
            self._selection = np.unique(np.concatenate(self._strokes))
            self._draw_selection()

    def _on_tol_slider(self, tenths: int) -> None:
        self.flat_tol.setValue(tenths / 10)  # → _on_tol_spin

    def _on_tol_spin(self, degrees: float) -> None:
        self.flat_slider.blockSignals(True)
        self.flat_slider.setValue(round(degrees * 10))
        self.flat_slider.blockSignals(False)
        if self._seeds:
            self._regrow_timer.start()

    def _regrow(self) -> None:
        self._regrow_timer.stop()
        if not self._seeds or self.doc is None:
            return
        try:
            self._selection, self._plane = planar_patch(self.doc.mesh, self._seeds,
                                                        self.flat_tol.value())
            self._plane_offset = float(
                plane_offsets(self.doc.mesh, self._selection, self._plane).max())
        except AlignError:
            self._selection, self._plane = np.empty(0, dtype=np.int64), None
        self._draw_selection()

    def _undo_click(self) -> None:
        if self._seeds:
            self._seeds.pop()
            if self._seeds:
                self._regrow()
                return
        elif self._strokes:
            self._strokes.pop()
            if self._strokes:
                self._selection = np.unique(np.concatenate(self._strokes))
                self._draw_selection()
                return
        self.clear_selection()

    def clear_selection(self) -> None:
        self._reset_selection()

    def _reset_selection(self) -> None:
        self._seeds, self._strokes = [], []
        self._selection = np.empty(0, dtype=np.int64)
        self._selection_faces = None
        self._plane = None
        self._draw_selection()

    def _draw_selection(self) -> None:
        if self._active and len(self._selection):
            self.viewer.show_region(SELECTION, self._selection, SELECTION_COLOR)
        else:
            self.viewer.remove_overlay(SELECTION)
        self._update_smooth_controls()

    def _update_smooth_controls(self) -> None:
        doc_ok = self.doc is not None and self._runner is None
        flatten = self._mode == FLATTEN
        brush = not flatten and self._brush_area()
        for w in (self.radius_row.itemAt(i).widget() for i in range(self.radius_row.count())):
            if w is not None:
                w.setVisible(brush)
        needs_pick = flatten or brush
        self.pick_btn.setVisible(needs_pick)
        self.undo_pick_btn.setVisible(needs_pick)
        self.clear_btn.setVisible(needs_pick)
        self.pick_btn.setEnabled(doc_ok)
        has = len(self._selection) > 0
        self.undo_pick_btn.setEnabled(doc_ok and has)
        self.clear_btn.setEnabled(doc_ok and has)
        if flatten:
            self.apply_btn.setEnabled(doc_ok and self._plane is not None)
        else:
            self.apply_btn.setEnabled(doc_ok and (has or not brush))
        unit = self.doc.unit.symbol if self.doc else ""
        if flatten:
            if self._plane is not None:
                text = (f"{len(self._selection):,} faces in {len(self._seeds)} area(s) · "
                        f"fit RMS {self._plane.rms:.4f} · farthest {self._plane_offset:.4f} "
                        f"{unit}")
            else:
                text = "Pick, then click a flat area (more clicks add areas)."
        elif brush:
            text = (f"{len(self._selection):,} faces selected" if has
                    else "Pick, then click (or keep clicking) where to smooth.")
        else:
            text = f"All {len(self.doc.mesh.faces):,} faces" if self.doc else ""
        self.selection_status.setText(text)

    def _apply_smooth(self) -> None:
        if self.doc is None or self._runner is not None:
            return
        mesh = self.doc.mesh
        vertices, faces = np.asarray(mesh.vertices), np.asarray(mesh.faces)
        if self._mode == FLATTEN:
            if self._plane is None:
                return
            job = ProcessJob(flatten_mesh, vertices=vertices, faces=faces,
                             selected=self._selection, origin=self._plane.origin,
                             normal=self._plane.normal)
            self._start(job, "flatten", "Flattening…")
        else:
            selected = self._selection if self._brush_area() else None
            job = ProcessJob(smooth_mesh, vertices=vertices, faces=faces, selected=selected,
                             strength=self.strength_spin.value(),
                             sharp_angle_deg=self.sharp_spin.value())
            self._start(job, "smooth", "Smoothing…")

    def _smooth_done(self, r: SmoothResult) -> None:
        unit = self.doc.unit.symbol
        if r.moved == 0:
            self.smooth_result.setText("No vertex could move: every selected vertex is on "
                                       "the selection's rim or an open boundary.")
            self.smooth_result.show()
            return
        name = "Flattened a plane" if self._job_kind == "flatten" else "Smoothed"
        mesh = trimesh.Trimesh(r.vertices, np.asarray(self.doc.mesh.faces), process=False)
        self.doc.replace_mesh(mesh, name, r.stats)
        self.smooth_result.setText(f"{name}: {r.moved:,} vertices moved, max "
                                   f"{r.max_move:.4f} · RMS {r.rms_move:.4f} {unit}")
        self.smooth_result.show()
        if self._job_kind == "flatten":
            self._reset_selection()  # done with that plane: ready for the next one
        else:
            # Same faces: a brushed selection stays (to smooth it again).
            self._selection_faces = np.asarray(mesh.faces)
        self.mesh_changed.emit()
        self.message.emit(f"{name} ({r.moved:,} vertices, max move {r.max_move:.4f} {unit})")

    # ================================================================ jobs

    def _start(self, job: ProcessJob, kind: str, text: str) -> None:
        self.stop_picking()
        self._job_kind = kind
        self._runner = ProcessRunner(job)
        self._runner.signals.progress.connect(self._on_progress)
        self._runner.signals.finished.connect(self._on_finished)
        self._runner.signals.failed.connect(self._on_failed)
        self._runner.signals.cancelled.connect(self._on_cancelled)
        self.job_label.setText(text)
        self.job_progress.setValue(0)
        self.job_box.show()
        self._update_reduce_controls()
        self._update_smooth_controls()
        QThreadPool.globalInstance().start(self._runner)

    def _current(self) -> bool:
        """Late signals from a cancelled job must not land in a newer one."""
        return self._runner is not None and self.sender() is self._runner.signals

    def _on_progress(self, fraction: float, text: str) -> None:
        if self._current():
            self.job_progress.setValue(int(fraction * 1000))
            if text:
                self.job_label.setText(text)

    def _on_finished(self, result) -> None:
        if not self._current():
            return
        kind = self._job_kind
        self._finish()
        if self.doc is None:
            return
        if kind == "reduce":
            self._reduce_done(result)
        else:
            self._smooth_done(result)
        self.document_changed()

    def _on_failed(self, message: str, details: str) -> None:
        if not self._current():
            return
        self._finish()
        self.message.emit(f"Failed: {message}")
        label = self.reduce_result if self._job_kind == "reduce" else self.smooth_result
        label.setText(f"Failed: {message}")
        label.setToolTip(details)
        label.show()

    def _on_cancelled(self) -> None:
        if self._current():
            self._finish()
            self.message.emit("Cancelled")

    def _finish(self) -> None:
        self._runner = None
        self.job_box.hide()
        self._update_reduce_controls()
        self._update_smooth_controls()

    def cancel_job(self) -> None:
        if self._runner is not None:
            self._runner.cancel()
            self._runner = None
            self.job_box.hide()
            self._update_reduce_controls()
            self._update_smooth_controls()
