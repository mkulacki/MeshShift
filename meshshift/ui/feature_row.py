"""One row of the datum-plane list: colour, name, and show / rename / delete."""

from __future__ import annotations

from PySide6.QtCore import QEvent, QSize, Qt, Signal
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from ..core.align import PlaneFeature
from . import theme
from .info_panel import ElidedLabel

KIND_LABELS = {"points": "Points", "region": "Region", "mid-plane": "Mid-plane"}


class FeatureRow(QWidget):
    visibility_toggled = Signal(bool)
    rename_committed = Signal(str)
    delete_clicked = Signal()

    def __init__(self, feature: PlaneFeature, unit_symbol: str, parent=None):
        super().__init__(parent)
        self.setObjectName("featureRow")
        self.setAttribute(Qt.WA_TranslucentBackground)
        self._name = feature.name

        layout = QHBoxLayout(self)
        layout.setContentsMargins(8, 6, 4, 6)
        layout.setSpacing(10)

        swatch = QLabel()
        swatch.setFixedSize(12, 12)
        swatch.setStyleSheet(f"background: {feature.color}; border-radius: 4px;")
        layout.addWidget(swatch)

        text = QVBoxLayout()
        text.setSpacing(0)
        self.name_label = ElidedLabel(feature.name, objectName="featureName")
        self.name_edit = QLineEdit(feature.name, objectName="featureNameEdit")
        self.name_edit.hide()
        self.name_edit.installEventFilter(self)
        self.name_edit.editingFinished.connect(self._commit)
        detail = feature.describe()
        if feature.plane.gap is not None or feature.plane.rms:
            detail += f" {unit_symbol}"
        self.detail_label = ElidedLabel(f"{KIND_LABELS.get(feature.kind, feature.kind)} · {detail}",
                                   objectName="featureDetail")
        text.addWidget(self.name_label)
        text.addWidget(self.name_edit)
        text.addWidget(self.detail_label)
        layout.addLayout(text, 1)

        self.eye = self._tool_button("Show / hide in viewport")
        self.eye.setCheckable(True)
        self.eye.setChecked(feature.visible)
        self.eye.toggled.connect(self._on_eye)
        rename = self._tool_button("Rename", "mdi6.pencil-outline")
        rename.clicked.connect(self.start_rename)
        delete = self._tool_button("Delete", "mdi6.delete-outline")
        delete.clicked.connect(self.delete_clicked)
        for b in (self.eye, rename, delete):
            layout.addWidget(b)
        self._apply_visible_style(feature.visible)

    def _tool_button(self, tooltip: str, icon: str | None = None) -> QToolButton:
        b = QToolButton(objectName="rowButton")
        b.setToolTip(tooltip)
        b.setIconSize(QSize(17, 17))
        b.setCursor(Qt.PointingHandCursor)
        if icon:
            b.setIcon(theme.icon(icon, theme.TEXT_MUTED))
        return b

    # ------------------------------------------------------------ visibility

    def _on_eye(self, visible: bool) -> None:
        self._apply_visible_style(visible)
        self.visibility_toggled.emit(visible)

    def _apply_visible_style(self, visible: bool) -> None:
        self.eye.setIcon(theme.icon("mdi6.eye-outline" if visible else "mdi6.eye-off-outline",
                                    theme.TEXT if visible else "#5a6170"))
        self.name_label.setProperty("hiddenFeature", not visible)
        theme.repolish(self.name_label)

    # ---------------------------------------------------------------- rename

    def start_rename(self) -> None:
        self.name_label.hide()
        self.name_edit.setText(self._name)
        self.name_edit.show()
        self.name_edit.setFocus()
        self.name_edit.selectAll()

    def _commit(self) -> None:
        if not self.name_edit.isVisible():
            return
        self._end_edit()
        new_name = self.name_edit.text().strip()
        if new_name and new_name != self._name:
            self.rename_committed.emit(new_name)

    def _end_edit(self) -> None:
        self.name_edit.hide()
        self.name_label.show()

    def eventFilter(self, obj, event):
        if obj is self.name_edit and event.type() == QEvent.KeyPress \
                and event.key() == Qt.Key_Escape:
            self._end_edit()  # cancel
            return True
        return super().eventFilter(obj, event)

    def mouseDoubleClickEvent(self, event):
        self.start_rename()
