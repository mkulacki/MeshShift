"""Start screen shown when no mesh is open."""

from __future__ import annotations

from pathlib import Path

import qtawesome as qta
from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QFrame, QLabel, QPushButton, QVBoxLayout, QWidget

from ..core.project import PROJECT_EXTENSION
from . import theme

MAX_RECENT_SHOWN = 5


class EmptyState(QWidget):
    open_requested = Signal()
    recent_requested = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("central")

        outer = QVBoxLayout(self)
        outer.setAlignment(Qt.AlignCenter)

        self.zone = QFrame(objectName="dropZone")
        self.zone.setFixedWidth(460)
        layout = QVBoxLayout(self.zone)
        layout.setContentsMargins(40, 40, 40, 32)
        layout.setSpacing(10)
        layout.setAlignment(Qt.AlignHCenter)

        art = QLabel()
        art.setPixmap(qta.icon("mdi6.cube-outline", color=theme.ACCENT).pixmap(72, 72))
        art.setAlignment(Qt.AlignCenter)
        title = QLabel("Open a mesh", objectName="emptyTitle", alignment=Qt.AlignCenter)
        subtitle = QLabel(
            "Drag & drop an STL file or a MeshShift project anywhere in this window",
            objectName="muted",
            alignment=Qt.AlignCenter,
        )
        browse = QPushButton(theme.icon("mdi6.folder-open-outline", "#ffffff"), "  Browse files",
                             objectName="primary")
        browse.setCursor(Qt.PointingHandCursor)
        browse.clicked.connect(self.open_requested)

        layout.addWidget(art)
        layout.addSpacing(6)
        layout.addWidget(title)
        layout.addWidget(subtitle)
        layout.addSpacing(14)
        layout.addWidget(browse, alignment=Qt.AlignHCenter)

        self.recent_title = QLabel("RECENT", objectName="cardTitle")
        self.recent_box = QVBoxLayout()
        self.recent_box.setSpacing(2)
        layout.addSpacing(18)
        layout.addWidget(self.recent_title)
        layout.addLayout(self.recent_box)

        outer.addWidget(self.zone)

    def set_recent_files(self, files: list[str]) -> None:
        while self.recent_box.count():
            self.recent_box.takeAt(0).widget().deleteLater()
        for path in files[:MAX_RECENT_SHOWN]:
            icon = ("mdi6.content-save-outline" if path.lower().endswith(PROJECT_EXTENSION)
                    else "mdi6.file-outline")
            button = QPushButton(theme.icon(icon, theme.TEXT_MUTED),
                                 f"  {Path(path).name}", objectName="link")
            button.setToolTip(path)
            button.setCursor(Qt.PointingHandCursor)
            button.clicked.connect(lambda _=False, p=path: self.recent_requested.emit(p))
            self.recent_box.addWidget(button)
        self.recent_title.setVisible(bool(files))

    def set_drag_active(self, active: bool) -> None:
        self.zone.setProperty("dragActive", active)
        theme.repolish(self.zone)
