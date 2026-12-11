"""Side panel tab for aligning the mesh: quick tools, datum features and
3-2-1 alignment."""

from __future__ import annotations

import numpy as np
from PySide6.QtCore import QSize, Qt, QTimer, Signal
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
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from ..core.align import (
    AXES,
    AlignError,
    PlaneFeature,
    alignment_transform,
    center_transform,
    floor_transform,
    grow_planar_region,
    mid_plane,
    mid_plane_from_faces,
    nearest_plane,
    plane_from_faces,
    plane_from_points,
    principal_axes_transform,
    rotation_transform,
)
from ..core.document import MeshDocument
from . import theme
from .feature_row import FeatureRow
from .info_panel import Card
from .viewer import MeshViewer

FEATURE_COLORS = ["#5b8cff", "#3ecf8e", "#f5a524", "#e879f9", "#22d3ee", "#ff5f6d"]
PICK_COLOR = "#ffd166"
PICK_OVERLAY = "pick"
PICK_OVERLAY_B = "pick-b"
PICK_COLOR_B = "#ff8a5b"
PICK_PREVIEW = "pick-preview"
NONE = "(none)"


def _button(text: str, icon: str | None = None, tooltip: str = "", object_name: str = ""):
    b = QPushButton(text)
    if icon:
        b.setIcon(theme.icon(icon, "#ffffff" if object_name == "primary" else theme.TEXT))
    if tooltip:
        b.setToolTip(tooltip)
    if object_name:
        b.setObjectName(object_name)
    b.setCursor(Qt.PointingHandCursor)
    return b


class AlignPanel(QWidget):
    transform_changed = Signal()
    modified = Signal()  # features changed (the document needs saving)
    message = Signal(str)

    def __init__(self, viewer: MeshViewer, parent=None):
        super().__init__(parent)
        self.setObjectName("sidePanelContent")
        self.viewer = viewer
        self.doc: MeshDocument | None = None
        self._active = False

        self._pick_mode: str | None = None  # "points" | "region" | "mid"
        self._pick_points: list[np.ndarray] = []
        self._pick_faces: list[int] = []
        self._region_seeds: list[int] = []
        self._seed_sides: list[int] = []  # mid: 0 = side A, 1 = side B per seed
        self._region_faces = np.empty(0, dtype=np.int64)
        self._side_faces = [np.empty(0, dtype=np.int64)] * 2  # mid: faces of A and B
        self._preview = None  # Plane being built
        self._preview_error = ""

        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 14, 14, 14)
        layout.setSpacing(12)
        layout.setSizeConstraint(QLayout.SetMinimumSize)  # scroll instead of squashing
        layout.addWidget(self._build_quick_card())
        layout.addWidget(self._build_features_card())
        layout.addWidget(self._build_align_card())
        layout.addStretch(1)

        # Only active while picking, so they don't steal keys from other widgets.
        self._pick_shortcuts = [
            QShortcut(QKeySequence(Qt.Key_Escape), viewer, self.cancel_pick,
                      context=Qt.WindowShortcut),
            QShortcut(QKeySequence(Qt.Key_Return), viewer, self.finish_pick,
                      context=Qt.WindowShortcut),
        ]
        self.set_document(None)

    # ================================================================ build

    def _build_quick_card(self) -> Card:
        card = Card("Quick align")
        row = QHBoxLayout()
        row.setSpacing(6)
        center = _button("Center", "mdi6.image-filter-center-focus",
                         "Move the bounding-box center to the origin")
        floor = _button("Floor", "mdi6.format-vertical-align-bottom",
                        "Center in X/Y and put the lowest point on Z = 0")
        auto = _button("Auto", "mdi6.axis-arrow",
                       "Rotate principal directions onto X (longest), Y, Z")
        center.clicked.connect(lambda: self._apply_quick("center"))
        floor.clicked.connect(lambda: self._apply_quick("floor"))
        auto.clicked.connect(lambda: self._apply_quick("auto"))
        for b in (center, floor, auto):
            row.addWidget(b)
        card.body.addLayout(row)

        # Rotation
        rot_label = QLabel("Rotate", objectName="key")
        self.axis_group = QButtonGroup(self)
        axis_row = QHBoxLayout()
        axis_row.setSpacing(4)
        axis_row.addWidget(rot_label)
        axis_row.addSpacing(8)
        for axis in "XYZ":
            b = QPushButton(axis, objectName="segment")
            b.setFixedWidth(34)
            b.setCheckable(True)
            b.setStyleSheet(f"QPushButton:checked {{ color: {theme.AXIS_COLORS[axis]}; }}")
            b.setCursor(Qt.PointingHandCursor)
            self.axis_group.addButton(b)
            axis_row.addWidget(b)
            if axis == "Z":
                b.setChecked(True)
        self.pivot_combo = QComboBox()
        self.pivot_combo.addItems(["Model center", "World origin"])
        self.pivot_combo.setToolTip("Rotation pivot")
        axis_row.addStretch(1)
        card.body.addLayout(axis_row)

        pivot_row = QHBoxLayout()
        pivot_row.addWidget(QLabel("Pivot", objectName="key"))
        pivot_row.addStretch(1)
        pivot_row.addWidget(self.pivot_combo)
        card.body.addLayout(pivot_row)

        step_row = QHBoxLayout()
        step_row.setSpacing(6)
        for text, angle, icon in (("-90°", -90, "mdi6.rotate-left"),
                                  ("+90°", 90, "mdi6.rotate-right"),
                                  ("180°", 180, None)):
            b = _button(text, icon)
            b.clicked.connect(lambda _=False, a=angle: self._rotate(a))
            step_row.addWidget(b)
        card.body.addLayout(step_row)

        custom_row = QHBoxLayout()
        custom_row.setSpacing(6)
        self.angle_spin = QDoubleSpinBox()
        self.angle_spin.setRange(-360, 360)
        self.angle_spin.setDecimals(2)
        self.angle_spin.setSuffix(" °")
        self.angle_spin.setValue(15)
        rotate = _button("Rotate", "mdi6.rotate-3d-variant")
        rotate.clicked.connect(lambda: self._rotate(self.angle_spin.value()))
        custom_row.addWidget(self.angle_spin, 1)
        custom_row.addWidget(rotate)
        card.body.addLayout(custom_row)

        reset = _button("Reset alignment", "mdi6.restore", "Back to the file's original position",
                        object_name="link")
        reset.clicked.connect(self._reset)
        card.body.addWidget(reset)
        self._quick_widgets = [center, floor, auto, rotate, reset, *self.axis_group.buttons()]
        self._quick_widgets += [step_row.itemAt(i).widget() for i in range(step_row.count())]
        return card

    def _build_features_card(self) -> Card:
        self.show_planes = QCheckBox("Show")
        self.show_planes.setChecked(True)
        self.show_planes.setToolTip("Show datum planes in the viewport")
        self.show_planes.toggled.connect(self._draw_features)
        card = Card("Datum planes", self.show_planes)
        row = QHBoxLayout()
        row.setSpacing(6)
        self.points_btn = _button("Points", "mdi6.vector-point",
                                  "Click 3 or more points on a flat area; a plane is fitted")
        self.region_btn = _button("Region", "mdi6.select-drag",
                                  "Click a flat area; connected faces with a similar normal "
                                  "are selected and a plane is fitted")
        self.mid_btn = _button("Mid-plane", "mdi6.format-align-middle",
                               "Click two opposite flat areas (e.g. the sides of a wall); "
                               "the plane halfway between them is created. With two planes "
                               "selected in the list, uses those instead")
        self.points_btn.clicked.connect(lambda: self.start_pick("points"))
        self.region_btn.clicked.connect(lambda: self.start_pick("region"))
        self.mid_btn.clicked.connect(self._on_mid_clicked)
        for b in (self.points_btn, self.region_btn, self.mid_btn):
            row.addWidget(b)
        card.body.addLayout(row)

        # Picking session box
        self.pick_box = QFrame(objectName="pickBox")
        pv = QVBoxLayout(self.pick_box)
        pv.setContentsMargins(12, 10, 12, 10)
        pv.setSpacing(8)
        self.pick_hint = QLabel(wordWrap=True)
        self.pick_status = QLabel(objectName="muted", wordWrap=True)
        self.pick_error = QLabel(objectName="errorText", wordWrap=True)
        self.pick_error.hide()
        tol_row = QHBoxLayout()
        self.tol_label = QLabel("Normal tolerance", objectName="key")
        self.tol_spin = QDoubleSpinBox()
        self.tol_spin.setRange(0.5, 45)
        self.tol_spin.setDecimals(1)
        self.tol_spin.setSuffix(" °")
        self.tol_spin.setValue(5)
        self.tol_spin.setToolTip("Raise for noisy scans, lower to stop at soft edges")
        self.tol_spin.valueChanged.connect(self._regrow_region)
        tol_row.addWidget(self.tol_label)
        tol_row.addStretch(1)
        tol_row.addWidget(self.tol_spin)
        buttons = QHBoxLayout()
        buttons.setSpacing(6)
        self.create_btn = _button("Create", "mdi6.check", object_name="primary")
        self.undo_pick_btn = _button("Undo", "mdi6.undo", "Remove the last click")
        cancel = _button("Cancel", "mdi6.close")
        self.create_btn.clicked.connect(self.finish_pick)
        self.undo_pick_btn.clicked.connect(self._undo_pick)
        cancel.clicked.connect(self.cancel_pick)
        buttons.addWidget(self.create_btn, 1)
        buttons.addWidget(self.undo_pick_btn)
        buttons.addWidget(cancel)
        pv.addWidget(self.pick_hint)
        pv.addLayout(tol_row)
        pv.addWidget(self.pick_status)
        pv.addWidget(self.pick_error)
        pv.addLayout(buttons)
        card.body.addWidget(self.pick_box)

        self.feature_list = QListWidget(objectName="featureList")
        self.feature_list.setSelectionMode(QListWidget.ExtendedSelection)
        self.feature_list.setVerticalScrollMode(QListWidget.ScrollPerPixel)
        self.feature_list.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.feature_list.itemSelectionChanged.connect(self._on_feature_selection)
        card.body.addWidget(self.feature_list)
        self.feature_hint = QLabel("Ctrl+click two parallel planes, then Mid-plane, for "
                                   "the plane between them · double-click a name to rename",
                                   objectName="muted", wordWrap=True)
        self.feature_hint.setStyleSheet("font-size: 8.5pt;")
        card.body.addWidget(self.feature_hint)
        QShortcut(QKeySequence.Delete, self.feature_list, self._delete_selected_features,
                  context=Qt.WidgetShortcut)
        return card

    def _build_align_card(self) -> Card:
        card = Card("3-2-1 alignment")
        help_text = QLabel(
            "1 turns its normal onto an axis · 2 fixes rotation about it · "
            "checked planes and 3 set the origin. A mid-plane centres the part.",
            objectName="muted", wordWrap=True)
        help_text.setStyleSheet("font-size: 8.5pt;")
        card.body.addWidget(help_text)

        grid = QGridLayout()
        grid.setHorizontalSpacing(8)
        grid.setVerticalSpacing(8)
        grid.addWidget(QLabel("Plane", objectName="cardTitle"), 0, 1)
        grid.addWidget(QLabel("Normal →", objectName="cardTitle"), 0, 2)
        grid.addWidget(QLabel("0", objectName="cardTitle", alignment=Qt.AlignCenter,
                              toolTip="Plane passes through the origin"), 0, 3)

        self.primary_combo, self.secondary_combo, self.tertiary_combo = (
            QComboBox(), QComboBox(), QComboBox())
        self.primary_axis, self.secondary_axis = QComboBox(), QComboBox()
        for combo in (self.primary_axis, self.secondary_axis):
            combo.addItems(list(AXES))
            combo.setMinimumWidth(64)
        self.primary_axis.setCurrentText("+Z")
        self.secondary_axis.setCurrentText("+X")
        self.primary_axis.currentTextChanged.connect(self._fix_secondary_axis)
        self.primary_origin, self.secondary_origin = QCheckBox(), QCheckBox()
        self.primary_origin.setChecked(True)
        self.secondary_origin.setChecked(True)
        tertiary_note = QLabel("✓", objectName="muted", alignment=Qt.AlignCenter)
        tertiary_note.setToolTip("The tertiary plane only sets the origin")

        for row, (label, combo, axis, origin) in enumerate((
            ("1", self.primary_combo, self.primary_axis, self.primary_origin),
            ("2", self.secondary_combo, self.secondary_axis, self.secondary_origin),
            ("3", self.tertiary_combo, None, tertiary_note),
        ), start=1):
            badge = QLabel(label, objectName="stepBadge", alignment=Qt.AlignCenter)
            grid.addWidget(badge, row, 0)
            combo.setMinimumWidth(80)
            grid.addWidget(combo, row, 1)
            if axis is not None:
                grid.addWidget(axis, row, 2)
            grid.addWidget(origin, row, 3, alignment=Qt.AlignCenter)
        grid.setColumnStretch(1, 1)
        card.body.addLayout(grid)

        self.align_error = QLabel(objectName="errorText", wordWrap=True)
        self.align_error.hide()
        card.body.addWidget(self.align_error)
        self.apply_btn = _button("Apply alignment", "mdi6.axis-arrow-lock",
                                 object_name="primary")
        self.apply_btn.clicked.connect(self._apply_alignment)
        card.body.addWidget(self.apply_btn)
        return card

    # ============================================================ document

    def set_document(self, doc: MeshDocument | None) -> None:
        self.cancel_pick()
        self.doc = doc
        enabled = doc is not None
        for w in [*self._quick_widgets, self.points_btn, self.region_btn, self.mid_btn,
                  self.feature_list,
                  self.primary_combo, self.secondary_combo, self.tertiary_combo,
                  self.primary_axis, self.secondary_axis, self.pivot_combo, self.angle_spin]:
            w.setEnabled(enabled)
        self._rebuild_features()

    # ========================================================= quick tools

    def _apply(self, matrix: np.ndarray, message: str) -> None:
        self.doc.apply(matrix)
        self.transform_changed.emit()
        self.message.emit(message)

    def _apply_quick(self, kind: str) -> None:
        if self.doc is None:
            return
        bounds = self.doc.current_bounds()
        if kind == "center":
            self._apply(center_transform(bounds), "Centered at origin")
        elif kind == "floor":
            self._apply(floor_transform(bounds), "Placed on floor")
        else:
            m = principal_axes_transform(self.doc.mesh) @ np.linalg.inv(self.doc.transform)
            self._apply(m, "Aligned to principal axes")

    def _rotate(self, angle: float) -> None:
        if self.doc is None:
            return
        axis = self.axis_group.checkedButton().text()
        if self.pivot_combo.currentIndex() == 0:
            bounds = self.doc.current_bounds()
            pivot = (bounds[0] + bounds[1]) / 2.0
        else:
            pivot = np.zeros(3)
        self._apply(rotation_transform(axis, angle, pivot), f"Rotated {angle:g}° about {axis}")

    def _reset(self) -> None:
        if self.doc is not None and not self.doc.is_identity:
            self.doc.reset_transform()
            self.transform_changed.emit()
            self.message.emit("Alignment reset")

    # ============================================================= picking

    def start_pick(self, mode: str) -> None:
        if self.doc is None:
            return
        self.cancel_pick()
        self._pick_mode = mode
        self.pick_box.show()
        region = mode in ("region", "mid")
        self.tol_label.setVisible(region)
        self.tol_spin.setVisible(region)
        if mode == "region":
            self.pick_hint.setText("<b>Click a flat area.</b> Click more areas that belong "
                                   "to the same plane to add them.")
        elif mode == "mid":
            self.pick_hint.setText("<b>Click a flat area, then the opposite one.</b> "
                                   "More clicks add areas to the nearer side.")
        else:
            self.pick_hint.setText("<b>Click 3 or more points</b> on a flat area. "
                                   "More points give a better fit.")
        for b in (self.points_btn, self.region_btn, self.mid_btn):
            b.setEnabled(False)
        self.viewer.set_pick_callback(self._on_pick)
        for shortcut in self._pick_shortcuts:
            shortcut.setEnabled(True)
        self._update_pick_status()

    def _on_pick(self, face: int, world_point: np.ndarray) -> None:
        if self._pick_mode == "points":
            self._pick_points.append(self.doc.to_original(world_point))
            self._pick_faces.append(face)
            self.viewer.show_points(PICK_OVERLAY, np.array(self._pick_points), PICK_COLOR)
        else:
            if self._pick_mode == "mid":
                self._seed_sides.append(self._mid_side(face, world_point))
            self._region_seeds.append(face)
            self._regrow_region()
            return
        self._update_preview()

    def _mid_side(self, face: int, world_point: np.ndarray) -> int:
        """Side a new mid-plane click belongs to: the first click is A, the next
        one off A's region is B, later ones go to the nearer side's plane."""
        a, b = self._side_faces
        if not len(a):
            return 0
        if not len(b):
            return 0 if np.isin(face, a) else 1
        try:
            planes = [plane_from_faces(self.doc.mesh, f) for f in self._side_faces]
        except AlignError:
            return 1
        return nearest_plane(planes, self.doc.to_original(world_point))

    def _regrow_region(self) -> None:
        if self._pick_mode not in ("region", "mid") or self.doc is None:
            return
        tol = self.tol_spin.value()
        regions = [grow_planar_region(self.doc.mesh, s, tol) for s in self._region_seeds]

        def union(parts):
            return np.unique(np.concatenate(parts)) if parts else np.empty(0, dtype=np.int64)

        if self._pick_mode == "region":
            self._region_faces = union(regions)
            self.viewer.show_region(PICK_OVERLAY, self._region_faces, PICK_COLOR)
        else:
            self._side_faces = [union([r for r, s in zip(regions, self._seed_sides) if s == side])
                                for side in (0, 1)]
            self._region_faces = union(self._side_faces)
            self.viewer.show_region(PICK_OVERLAY, self._side_faces[0], PICK_COLOR)
            self.viewer.show_region(PICK_OVERLAY_B, self._side_faces[1], PICK_COLOR_B)
        self._update_preview()

    def _update_preview(self) -> None:
        self._preview = None
        self._preview_error = ""
        try:
            if self._pick_mode == "points" and len(self._pick_points) >= 3:
                self._preview = plane_from_points(self.doc.mesh, np.array(self._pick_points),
                                                  np.array(self._pick_faces))
            elif self._pick_mode == "region" and len(self._region_faces):
                self._preview = plane_from_faces(self.doc.mesh, self._region_faces)
            elif self._pick_mode == "mid" and all(len(f) for f in self._side_faces):
                self._preview = mid_plane_from_faces(self.doc.mesh, *self._side_faces)
        except AlignError as exc:
            self._preview = None
            self._preview_error = str(exc)
        if self._preview is not None:
            self.viewer.show_plane(PICK_PREVIEW, self._preview, PICK_COLOR, highlighted=True)
        else:
            self.viewer.remove_overlay(PICK_PREVIEW)
        self._update_pick_status()

    def _update_pick_status(self) -> None:
        unit = self.doc.unit.symbol if self.doc else ""
        if self._pick_mode == "points":
            text = f"{len(self._pick_points)} point(s)"
        elif self._pick_mode == "mid":
            a, b = (len(f) for f in self._side_faces)
            text = f"Side A {a:,} · side B {b:,} face(s)"
        else:
            text = f"{len(self._region_faces):,} face(s) in {len(self._region_seeds)} area(s)"
        if self._preview is not None:
            if self._preview.gap is not None:
                text += f" · gap {self._preview.gap:.4f} {unit}"
            text += f" · fit RMS {self._preview.rms:.4f} {unit}"
        self.pick_status.setText(text)
        self.pick_error.setText(self._preview_error)
        self.pick_error.setVisible(bool(self._preview_error))
        self.create_btn.setEnabled(self._preview is not None)
        self.undo_pick_btn.setEnabled(bool(self._pick_points or self._region_seeds))

    def _undo_pick(self) -> None:
        if self._pick_mode == "points" and self._pick_points:
            self._pick_points.pop()
            self._pick_faces.pop()
            self.viewer.show_points(PICK_OVERLAY, np.array(self._pick_points), PICK_COLOR)
            self._update_preview()
        elif self._pick_mode in ("region", "mid") and self._region_seeds:
            self._region_seeds.pop()
            if self._pick_mode == "mid":
                self._seed_sides.pop()
            self._regrow_region()

    def finish_pick(self) -> None:
        if self._pick_mode is None or self._preview is None:
            return
        mid = self._pick_mode == "mid"
        feature = PlaneFeature(
            name=self.doc.next_feature_name("Mid") if mid else self.doc.next_feature_name(),
            kind="mid-plane" if mid else self._pick_mode,
            plane=self._preview,
            points=np.array(self._pick_points) if self._pick_mode == "points" else None,
            faces=self._region_faces.copy() if self._pick_mode != "points" else None,
            color=self._next_color(),
        )
        self.doc.add_feature(feature)
        self.cancel_pick()
        self._features_changed(select=feature.name)
        self.message.emit(f"Created {feature.name} ({feature.describe()})")

    def cancel_pick(self) -> None:
        self._pick_mode = None
        self._pick_points, self._pick_faces = [], []
        self._region_seeds, self._seed_sides = [], []
        self._region_faces = np.empty(0, dtype=np.int64)
        self._side_faces = [np.empty(0, dtype=np.int64)] * 2
        self._preview = None
        self._preview_error = ""
        self.viewer.set_pick_callback(None)
        for shortcut in self._pick_shortcuts:
            shortcut.setEnabled(False)
        for overlay in (PICK_OVERLAY, PICK_OVERLAY_B, PICK_PREVIEW):
            self.viewer.remove_overlay(overlay)
        self.pick_box.hide()
        enabled = self.doc is not None
        for b in (self.points_btn, self.region_btn, self.mid_btn):
            b.setEnabled(enabled)

    # ============================================================ features

    def _next_color(self) -> str:
        """First palette colour not used yet, so planes keep distinct colours."""
        used = {f.color for f in self.doc.features}
        for color in FEATURE_COLORS:
            if color not in used:
                return color
        return FEATURE_COLORS[len(self.doc.features) % len(FEATURE_COLORS)]

    def _features_changed(self, select: str | None = None) -> None:
        """Rebuild after a feature was added/removed/renamed. Deferred because it
        is usually triggered from a signal of a row widget that gets replaced."""
        self.modified.emit()
        QTimer.singleShot(0, lambda: self._rebuild_features(select))

    def _rebuild_features(self, select: str | None = None) -> None:
        features = self.doc.features if self.doc else []
        selected = select and {select} or {f.name for f in self._selected_features()}
        unit = self.doc.unit.symbol if self.doc else ""
        self.feature_list.blockSignals(True)
        self.feature_list.clear()
        for f in features:
            item = QListWidgetItem()
            item.setData(Qt.UserRole, f.name)
            row = FeatureRow(f, unit)
            row.visibility_toggled.connect(lambda v, f=f: self._set_visible(f, v))
            row.rename_committed.connect(lambda name, f=f: self._rename(f, name))
            row.delete_clicked.connect(lambda f=f: self._delete([f]))
            item.setSizeHint(QSize(0, row.sizeHint().height()))  # width: the list's (labels elide)
            self.feature_list.addItem(item)
            self.feature_list.setItemWidget(item, row)
            item.setSelected(f.name in selected)
        self.feature_list.blockSignals(False)
        self._fit_list_height()
        self.feature_list.setVisible(bool(features))
        self.feature_hint.setVisible(bool(features))
        self._rebuild_align_combos()
        self._draw_features()

    def _fit_list_height(self, max_rows: int = 6) -> None:
        rows = [self.feature_list.sizeHintForRow(i) for i in range(self.feature_list.count())]
        visible = sum(rows[:max_rows])
        self.feature_list.setFixedHeight(visible + 2 * self.feature_list.frameWidth() + 10)

    def _selected_features(self) -> list[PlaneFeature]:
        if self.doc is None:
            return []
        names = {item.data(Qt.UserRole) for item in self.feature_list.selectedItems()}
        return [f for f in self.doc.features if f.name in names]

    def _on_feature_selection(self) -> None:
        self._draw_features()

    def _set_visible(self, feature: PlaneFeature, visible: bool) -> None:
        self.doc.set_feature_visible(feature, visible)
        self.modified.emit()
        self._draw_features()

    def _rename(self, feature: PlaneFeature, name: str) -> None:
        old = feature.name
        try:
            self.doc.rename_feature(feature, name)
        except ValueError as exc:
            self.message.emit(str(exc))
            QTimer.singleShot(0, self._rebuild_features)
            return
        # Keep the alignment slots pointing at the renamed plane.
        for combo in (self.primary_combo, self.secondary_combo, self.tertiary_combo):
            if combo.currentText() == old:
                combo.setItemText(combo.currentIndex(), feature.name)
        self._features_changed(select=feature.name)
        self.message.emit(f"Renamed {old} to {feature.name}")

    def _delete(self, features: list[PlaneFeature]) -> None:
        for f in features:
            self.doc.remove_feature(f)
        self._features_changed()
        names = ", ".join(f.name for f in features)
        self.message.emit(f"Deleted {names}")

    def set_active(self, active: bool) -> None:
        """Called when the Align tab is shown or hidden; planes are only drawn
        while aligning."""
        self._active = active
        if not active:
            self.cancel_pick()
        self._draw_features()

    def _draw_features(self) -> None:
        self.viewer.remove_overlays("feature:")
        if self.doc is None or not self._active or not self.show_planes.isChecked():
            return
        selected = {f.name for f in self._selected_features()}
        for i, f in enumerate(self.doc.features):
            if f.visible:
                self.viewer.show_plane(f"feature:{i}", f.plane, f.color,
                                       highlighted=f.name in selected)

    def _delete_selected_features(self) -> None:
        features = self._selected_features()
        if features:
            self._delete(features)

    def _on_mid_clicked(self) -> None:
        """Two planes selected in the list: the plane between them; else pick
        the two sides in the viewport."""
        features = self._selected_features()
        if len(features) == 2:
            self._create_mid_plane(*features)
        else:
            self.start_pick("mid")

    def _create_mid_plane(self, a: PlaneFeature, b: PlaneFeature) -> None:
        try:
            plane = mid_plane(a.plane, b.plane)
        except AlignError as exc:
            self.message.emit(str(exc))
            self._show_error(str(exc))
            return
        feature = PlaneFeature(name=self.doc.next_feature_name("Mid"), kind="mid-plane",
                               plane=plane, color=self._next_color())
        self.doc.add_feature(feature)
        self._features_changed(select=feature.name)
        unit = self.doc.unit.symbol
        self.message.emit(f"Created {feature.name} between {a.name} and {b.name} "
                          f"(gap {plane.gap:.3f} {unit})")

    # =========================================================== alignment

    def _rebuild_align_combos(self) -> None:
        names = [f.name for f in self.doc.features] if self.doc else []
        defaults = [0, 1, 2]
        for slot, combo in enumerate((self.primary_combo, self.secondary_combo,
                                      self.tertiary_combo)):
            previous = combo.currentText()
            combo.blockSignals(True)
            combo.clear()
            if slot > 0:
                combo.addItem(NONE)
            combo.addItems(names)
            if previous in names or previous == NONE:
                combo.setCurrentText(previous)
            elif slot > 0:
                combo.setCurrentText(NONE)
            elif names:
                combo.setCurrentIndex(min(defaults[slot], len(names) - 1))
            combo.blockSignals(False)
        self.apply_btn.setEnabled(bool(names))
        self._show_error("")

    def _fix_secondary_axis(self, primary: str) -> None:
        if self.secondary_axis.currentText()[-1] == primary[-1]:
            self.secondary_axis.setCurrentText("+Y" if primary[-1] == "X" else "+X")

    def _feature_by_name(self, name: str) -> PlaneFeature | None:
        return self.doc.feature_named(name)

    def _apply_alignment(self) -> None:
        if self.doc is None:
            return
        t = self.doc.transform

        def current(combo):
            f = self._feature_by_name(combo.currentText())
            return f.plane.transformed(t) if f else None

        primary = current(self.primary_combo)
        secondary = current(self.secondary_combo)
        tertiary = current(self.tertiary_combo)
        if primary is None:
            self._show_error("Choose a primary plane")
            return
        try:
            m = alignment_transform(
                primary, self.primary_axis.currentText(),
                secondary, self.secondary_axis.currentText() if secondary else None,
                tertiary,
                primary_origin=self.primary_origin.isChecked(),
                secondary_origin=self.secondary_origin.isChecked(),
            )
        except AlignError as exc:
            self._show_error(str(exc))
            return
        self._show_error("")
        self._apply(m, "Alignment applied")

    def _show_error(self, text: str) -> None:
        self.align_error.setText(text)
        self.align_error.setVisible(bool(text))
