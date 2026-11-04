"""Side panel showing information about the open mesh."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QComboBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLayout,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from ..core.document import MeshDocument
from ..core.units import UNITS, Unit, unit_by_key
from . import theme

DASH = "—"


class ElidedLabel(QLabel):
    """Single-line label that elides long text in the middle (paths)."""

    def __init__(self, text: str = "", parent=None, **kwargs):
        super().__init__(parent, **kwargs)
        self._full = text
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.setText(text)

    def setText(self, text: str) -> None:
        self._full = text
        self.setToolTip(text)
        self._update()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._update()

    def _update(self):
        elided = self.fontMetrics().elidedText(self._full, Qt.ElideMiddle, max(self.width(), 10))
        super().setText(elided)


class Card(QFrame):
    def __init__(self, title: str, header_widget: QWidget | None = None):
        super().__init__(objectName="card")
        self.body = QVBoxLayout(self)
        self.body.setContentsMargins(16, 14, 16, 16)
        self.body.setSpacing(10)
        header = QHBoxLayout()
        header.addWidget(QLabel(title.upper(), objectName="cardTitle"))
        header.addStretch(1)
        if header_widget is not None:
            header.addWidget(header_widget)
        self.body.addLayout(header)


class InfoPanel(QWidget):
    unit_changed = Signal(object)  # Unit

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("sidePanelContent")
        self._doc: MeshDocument | None = None
        self._values: dict[str, QLabel] = {}

        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 14, 14, 14)
        layout.setSpacing(12)
        layout.setSizeConstraint(QLayout.SetMinimumSize)  # scroll instead of squashing

        # File
        file_card = Card("File")
        self.file_name = QLabel(DASH, objectName="fileName")
        self.file_name.setWordWrap(True)
        self.file_name.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.folder = ElidedLabel(DASH, objectName="muted")
        badges = QHBoxLayout()
        badges.setSpacing(6)
        self.watertight_badge = QLabel(objectName="badge")
        self.winding_badge = QLabel(objectName="badge")
        badges.addWidget(self.watertight_badge)
        badges.addWidget(self.winding_badge)
        badges.addStretch(1)
        file_card.body.addWidget(self.file_name)
        file_card.body.addWidget(self.folder)
        file_card.body.addLayout(badges)
        layout.addWidget(file_card)

        # Dimensions, with the unit selector
        self.unit_combo = QComboBox()
        for unit in UNITS:
            self.unit_combo.addItem(f"{unit.name} ({unit.symbol})", unit.key)
        self.unit_combo.setToolTip("Unit the file's coordinates are in")
        self.unit_combo.currentIndexChanged.connect(self._on_unit_index_changed)
        dims_card = Card("Dimensions", self.unit_combo)
        tiles = QHBoxLayout()
        tiles.setSpacing(8)
        self._axis_values: dict[str, QLabel] = {}
        for axis, color in theme.AXIS_COLORS.items():
            tiles.addWidget(self._axis_tile(axis, color))
        dims_card.body.addLayout(tiles)
        dims_card.body.addLayout(self._rows(["Center", "Surface area", "Volume"]))
        layout.addWidget(dims_card)

        # Mesh
        mesh_card = Card("Mesh")
        mesh_card.body.addLayout(self._rows(["Triangles", "Vertices", "Bodies"]))
        layout.addWidget(mesh_card)

        layout.addStretch(1)
        self.clear()

    # ------------------------------------------------------------- building

    def _axis_tile(self, axis: str, color: str) -> QFrame:
        tile = QFrame(objectName="axisTile")
        v = QVBoxLayout(tile)
        v.setContentsMargins(10, 8, 10, 8)
        v.setSpacing(2)
        letter = QLabel(axis)
        letter.setStyleSheet(f"color: {color}; font-weight: 700; font-size: 9pt;")
        value = QLabel(DASH, objectName="axisValue")
        value.setTextInteractionFlags(Qt.TextSelectableByMouse)
        unit = QLabel("", objectName="muted")
        v.addWidget(letter)
        v.addWidget(value)
        v.addWidget(unit)
        self._axis_values[axis] = value
        self._axis_values[axis + "_unit"] = unit
        return tile

    def _rows(self, keys: list[str]) -> QGridLayout:
        grid = QGridLayout()
        grid.setHorizontalSpacing(12)
        grid.setVerticalSpacing(8)
        for row, key in enumerate(keys):
            grid.addWidget(QLabel(key, objectName="key"), row, 0)
            value = QLabel(DASH, objectName="value", alignment=Qt.AlignRight | Qt.AlignVCenter)
            value.setTextInteractionFlags(Qt.TextSelectableByMouse)
            grid.addWidget(value, row, 1)
            self._values[key] = value
        grid.setColumnStretch(1, 1)
        return grid

    # --------------------------------------------------------------- units

    def unit(self) -> Unit:
        return unit_by_key(self.unit_combo.currentData())

    def set_unit(self, unit: Unit) -> None:
        """Select a unit without emitting unit_changed."""
        self.unit_combo.blockSignals(True)
        self.unit_combo.setCurrentIndex(self.unit_combo.findData(unit.key))
        self.unit_combo.blockSignals(False)
        self._refresh()

    def _on_unit_index_changed(self, _index: int) -> None:
        self._refresh()
        self.unit_changed.emit(self.unit())

    # ------------------------------------------------------------- content

    def clear(self) -> None:
        self._doc = None
        self._refresh()

    def show_document(self, doc: MeshDocument) -> None:
        self._doc = doc
        self.set_unit(doc.unit)

    def _refresh(self) -> None:
        doc, unit = self._doc, self.unit()
        for axis in theme.AXIS_COLORS:
            self._axis_values[axis + "_unit"].setText(unit.symbol)

        if doc is None:
            self.file_name.setText("No mesh loaded")
            self.folder.setText("Open or drop an STL file")
            for label in self._values.values():
                label.setText(DASH)
            for axis in theme.AXIS_COLORS:
                self._axis_values[axis].setText(DASH)
            self._set_badge(self.watertight_badge, "none", "No data")
            self.winding_badge.hide()
            return

        s = doc.stats
        self.file_name.setText(doc.name)
        # For a project show which mesh it uses; for a plain mesh, where it lives.
        where = str(doc.path) if doc.project_path else str(doc.path.parent)
        self.folder.setText(f"Edited, not saved · {where}" if doc.is_edited else where)
        for axis, size in zip(theme.AXIS_COLORS, s.size):
            self._axis_values[axis].setText(f"{size:,.3f}")
        c = s.center
        values = {
            "Center": f"{c[0]:.2f}, {c[1]:.2f}, {c[2]:.2f}",
            "Surface area": unit.format_area(s.surface_area, 2),
            "Volume": unit.format_volume(s.volume, 2) if s.volume is not None else "Open mesh",
            "Triangles": f"{s.triangles:,}",
            "Vertices": f"{s.vertices:,}",
            "Bodies": str(s.bodies),
        }
        for key, text in values.items():
            self._values[key].setText(text)

        if s.watertight:
            self._set_badge(self.watertight_badge, "ok", "Watertight")
        else:
            self._set_badge(self.watertight_badge, "warn", "Not watertight")
        self.winding_badge.show()
        if s.winding_consistent:
            self._set_badge(self.winding_badge, "ok", "Consistent normals")
        else:
            self._set_badge(self.winding_badge, "warn", "Inconsistent normals")

    @staticmethod
    def _set_badge(label: QLabel, state: str, text: str) -> None:
        label.setText(text)
        label.setProperty("state", state)
        theme.repolish(label)
