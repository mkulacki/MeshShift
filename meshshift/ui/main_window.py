"""Application main window."""

from __future__ import annotations

import os
from pathlib import Path

from PySide6.QtCore import QLocale, QSettings, QSize, Qt, QThreadPool
from PySide6.QtGui import QAction, QActionGroup, QKeySequence
from PySide6.QtWidgets import (
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMenu,
    QMessageBox,
    QScrollArea,
    QSizePolicy,
    QSplitter,
    QStackedWidget,
    QTabWidget,
    QToolButton,
    QWidget,
)

from .. import __version__
from ..core.document import MeshDocument
from ..core.io import SUPPORTED_EXTENSIONS, is_supported
from ..core.project import PROJECT_EXTENSION, is_project, save_project
from ..core.units import Unit, unit_by_key
from . import theme
from ..core.convert import to_polydata
from ..core.process import shutdown_workers
from .align_panel import AlignPanel
from .empty_state import EmptyState
from .info_panel import InfoPanel
from .mesh_panel import MeshPanel
from .updater import Updater
from .viewer import DisplayMode, MeshViewer
from .workers import LoadMeshJob

MAX_RECENT = 10
PANEL_WIDTH = 360
PROJECT_FILTER = f"MeshShift project (*{PROJECT_EXTENSION})"


def open_dialog_filter() -> str:
    mesh_patterns = " ".join(f"*{ext}" for ext in SUPPORTED_EXTENSIONS)
    per_format = ";;".join(f"{name} mesh (*{ext})" for ext, name in SUPPORTED_EXTENSIONS.items())
    return (f"Projects and meshes (*{PROJECT_EXTENSION} {mesh_patterns});;"
            f"{PROJECT_FILTER};;{per_format};;All files (*)")

DISPLAY_MODE_ICONS = {
    DisplayMode.SURFACE: "mdi6.cube",
    DisplayMode.SURFACE_EDGES: "mdi6.cube-scan",
    DisplayMode.WIREFRAME: "mdi6.cube-outline",
}


class MainWindow(QMainWindow):
    def __init__(self):
        # Spin boxes use a decimal point like every result text (not the system's comma).
        QLocale.setDefault(QLocale.c())
        super().__init__()
        self.setWindowTitle("MeshShift")
        self.setWindowIcon(theme.icon("mdi6.cube-outline", theme.ACCENT))
        self.resize(1440, 900)
        self.setAcceptDrops(True)

        self.settings = QSettings()  # organisation / application names from the QApplication
        self.updater = Updater(self, self.settings)
        self.document: MeshDocument | None = None
        self._loading_job: LoadMeshJob | None = None

        # Central area: start screen / 3D viewport, plus the side panel.
        self.viewer = MeshViewer(self)
        self.empty_state = EmptyState()
        self.stack = QStackedWidget()
        self.stack.addWidget(self.empty_state)
        self.stack.addWidget(self.viewer)

        self.info_panel = InfoPanel()
        self.info_panel.set_unit(unit_by_key(self.settings.value("units/default")))
        self.info_panel.unit_changed.connect(self._on_unit_changed)
        self.align_panel = AlignPanel(self.viewer)
        self.align_panel.transform_changed.connect(self._on_transform_changed)
        self.align_panel.modified.connect(self._update_title)
        self.align_panel.message.connect(lambda text: self.statusBar().showMessage(text, 6000))
        self.mesh_panel = MeshPanel(self.viewer)
        self.mesh_panel.mesh_changed.connect(self._on_mesh_changed)
        self.mesh_panel.message.connect(lambda text: self.statusBar().showMessage(text, 6000))

        self.side_panel = QTabWidget(objectName="sideTabs")
        self.side_panel.setDocumentMode(True)
        self.side_panel.addTab(self._scrolling(self.info_panel),
                               theme.icon("mdi6.information-outline"), "Info")
        self.side_panel.addTab(self._scrolling(self.align_panel),
                               theme.icon("mdi6.axis-arrow"), "Align")
        self.side_panel.addTab(self._scrolling(self.mesh_panel),
                               theme.icon("mdi6.vector-triangle"), "Mesh")
        self.side_panel.currentChanged.connect(self._on_tab_changed)
        self.side_panel.setMinimumWidth(PANEL_WIDTH)

        splitter = QSplitter(Qt.Horizontal)
        splitter.setHandleWidth(1)
        splitter.addWidget(self.stack)
        splitter.addWidget(self.side_panel)
        splitter.setStretchFactor(0, 1)
        splitter.setCollapsible(0, False)
        splitter.setSizes([self.width() - PANEL_WIDTH, PANEL_WIDTH])
        self.setCentralWidget(splitter)

        self.empty_state.open_requested.connect(self.open_dialog)
        self.empty_state.recent_requested.connect(self.open_file)

        self._create_actions()
        self._create_toolbar()
        self._create_status_bar()
        self._rebuild_recent()
        self._set_mesh_actions_enabled(False)

        geometry = self.settings.value("window/geometry")
        if geometry is not None:
            self.restoreGeometry(geometry)

    @staticmethod
    def _scrolling(widget: QWidget) -> QScrollArea:
        area = QScrollArea(objectName="sidePanel")
        area.setWidget(widget)
        area.setWidgetResizable(True)
        area.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        return area

    # -------------------------------------------------------------- actions

    def _action(self, text, icon=None, slot=None, shortcut=None, checkable=False,
                checked=False):
        action = QAction(text, self)
        if icon:
            action.setIcon(theme.icon(icon))
        if shortcut:
            action.setShortcut(QKeySequence(shortcut))
            action.setToolTip(f"{text.replace('&', '').rstrip('…')}  ({action.shortcut().toString()})")
        if checkable:
            action.setCheckable(True)
            action.setChecked(checked)
            if slot:
                action.toggled.connect(slot)
        elif slot:
            action.triggered.connect(slot)
        self.addAction(action)  # keep shortcuts active even when only in a menu
        return action

    def _create_actions(self):
        v = self.viewer
        self.open_act = self._action("&Open…", "mdi6.folder-open-outline", self.open_dialog,
                                     QKeySequence.Open)
        self.save_act = self._action("&Save project", "mdi6.content-save-outline",
                                     self.save_project, QKeySequence.Save)
        self.save_as_act = self._action("Save project &as…", "mdi6.content-save-edit-outline",
                                        self.save_project_as, "Ctrl+Shift+S")
        self.screenshot_act = self._action("Save &screenshot…", "mdi6.camera-outline",
                                           self.save_screenshot, "F12")
        self.export_act = self._action("&Export mesh…", "mdi6.file-export-outline",
                                       self.export_mesh, "Ctrl+E")
        self.close_act = self._action("&Close mesh", "mdi6.close", self.close_mesh, "Ctrl+W")
        self.undo_act = self._action("Undo", "mdi6.undo", self.undo, QKeySequence.Undo)
        self.redo_act = self._action("Redo", "mdi6.redo", self.redo, "Ctrl+Y")
        self.align_act = self._action("Align", "mdi6.axis-arrow-lock",
                                      lambda: self.show_tab(self.align_panel), "Ctrl+L")
        self.mesh_act = self._action("Mesh", "mdi6.vector-triangle",
                                     lambda: self.show_tab(self.mesh_panel), "Ctrl+M")
        self.exit_act = self._action("E&xit", None, self.close, QKeySequence.Quit)

        self.fit_act = self._action("Fit to view", "mdi6.fit-to-screen-outline", v.fit, "F")
        self.view_acts = [
            self._action("Isometric", None, v.view_isometric, "0"),
            self._action("Front", None, v.view_front, "1"),
            self._action("Back", None, v.view_back, "Ctrl+1"),
            self._action("Right", None, v.view_right, "3"),
            self._action("Left", None, v.view_left, "Ctrl+3"),
            self._action("Top", None, v.view_top, "7"),
            self._action("Bottom", None, v.view_bottom, "Ctrl+7"),
        ]

        self.mode_group = QActionGroup(self)
        self.mode_acts = {}
        for mode, key in zip(DisplayMode, ("S", "E", "W")):
            act = self._action(mode.value, DISPLAY_MODE_ICONS[mode], shortcut=key,
                               checkable=True, checked=mode is DisplayMode.SURFACE)
            act.triggered.connect(lambda _=False, m=mode: v.set_display_mode(m))
            self.mode_group.addAction(act)
            self.mode_acts[mode] = act

        self.bbox_act = self._action("Bounding box", "mdi6.vector-square",
                                     v.set_bounding_box_visible, "B", checkable=True)
        self.grid_act = self._action("Floor grid", "mdi6.grid", v.set_floor_grid_visible, "G",
                                     checkable=True)
        self.axes_act = self._action("Orientation axes", "mdi6.axis-arrow",
                                     v.set_orientation_axes_visible, "A", checkable=True,
                                     checked=True)
        self.origin_act = self._action("World origin", "mdi6.crosshairs-gps",
                                       v.set_world_origin_visible, "O", checkable=True,
                                       checked=True)
        self.ortho_act = self._action("Parallel projection", "mdi6.perspective-less",
                                      v.set_parallel_projection, "P", checkable=True)
        self.panel_act = self._action("Info panel", "mdi6.page-layout-sidebar-right",
                                      self.side_panel.setVisible, "I", checkable=True,
                                      checked=True)
        self.about_act = self._action("About MeshShift", "mdi6.information-outline",
                                      self.show_about)
        self.update_act = self._action("Check for &updates…", "mdi6.update",
                                       lambda: self.updater.check(manual=True))
        self.update_on_start_act = self._action(
            "Check for updates on start", None, self.updater.set_check_on_start,
            checkable=True, checked=self.updater.check_on_start)

    def _create_toolbar(self):
        tb = self.addToolBar("Main")
        tb.setObjectName("main_toolbar")
        tb.setMovable(False)
        tb.setFloatable(False)
        tb.setIconSize(QSize(20, 20))
        tb.toggleViewAction().setVisible(False)
        tb.setContextMenuPolicy(Qt.PreventContextMenu)

        # App menu replaces the classic menu bar.
        self.app_menu = QMenu(self)
        self.app_menu.addAction(self.open_act)
        self.recent_menu = self.app_menu.addMenu(theme.icon("mdi6.history"), "Open recent")
        self.app_menu.addAction(self.save_act)
        self.app_menu.addAction(self.save_as_act)
        self.app_menu.addAction(self.close_act)
        self.app_menu.addSeparator()
        self.app_menu.addAction(self.export_act)
        self.app_menu.addAction(self.screenshot_act)
        self.app_menu.addSeparator()
        self.app_menu.addAction(self.update_act)
        self.app_menu.addAction(self.update_on_start_act)
        self.app_menu.addAction(self.about_act)
        self.app_menu.addAction(self.exit_act)
        tb.addWidget(self._menu_button("mdi6.menu", "Menu", self.app_menu))

        brand = QWidget()
        bl = QHBoxLayout(brand)
        bl.setContentsMargins(4, 0, 4, 0)
        bl.setSpacing(0)
        bl.addWidget(QLabel("Mesh", objectName="brand"))
        bl.itemAt(0).widget().setStyleSheet("padding-right: 0;")
        bl.addWidget(QLabel("Shift", objectName="brandAccent"))
        tb.addWidget(brand)
        tb.addSeparator()

        tb.addAction(self.open_act)
        tb.addAction(self.save_act)
        tb.addAction(self.export_act)
        tb.addSeparator()
        tb.addActions([self.undo_act, self.redo_act])
        tb.addSeparator()

        tb.addAction(self.fit_act)
        views_menu = QMenu(self)
        views_menu.addActions(self.view_acts)
        self.views_button = self._menu_button("mdi6.video-3d", "Standard views", views_menu,
                                              text="Views")
        tb.addWidget(self.views_button)
        tb.addAction(self.ortho_act)
        tb.addSeparator()

        tb.addActions(list(self.mode_acts.values()))
        tb.addSeparator()
        tb.addActions([self.bbox_act, self.grid_act, self.origin_act, self.axes_act])
        tb.addSeparator()
        for act in (self.align_act, self.mesh_act):
            tb.addAction(act)
            tb.widgetForAction(act).setToolButtonStyle(Qt.ToolButtonTextBesideIcon)

        spacer = QWidget()
        spacer.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        tb.addWidget(spacer)
        tb.addAction(self.screenshot_act)
        tb.addAction(self.panel_act)

    def _menu_button(self, icon: str, tooltip: str, menu: QMenu, text: str = "") -> QToolButton:
        button = QToolButton()
        button.setIcon(theme.icon(icon))
        button.setToolTip(tooltip)
        button.setMenu(menu)
        button.setPopupMode(QToolButton.InstantPopup)
        if text:
            button.setText(text)
            button.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        return button

    def _create_status_bar(self):
        bar = self.statusBar()
        bar.setSizeGripEnabled(False)
        self.status_tris = QLabel()
        self.status_unit = QLabel()
        bar.addPermanentWidget(self.status_tris)
        bar.addPermanentWidget(self.status_unit)
        self._update_status_widgets()
        bar.showMessage("Ready")

    def _update_status_widgets(self):
        unit = self.info_panel.unit()
        self.status_unit.setText(f"Units: {unit.symbol}")
        if self.document is not None:
            self.status_tris.setText(f"{self.document.stats.triangles:,} triangles")
        else:
            self.status_tris.setText("")

    def _set_mesh_actions_enabled(self, enabled: bool):
        for act in [self.close_act, self.screenshot_act, self.export_act, self.fit_act,
                    self.align_act, self.mesh_act, self.save_act, self.save_as_act, *self.view_acts]:
            act.setEnabled(enabled)
        self.views_button.setEnabled(enabled)
        self.stack.setCurrentWidget(self.viewer if enabled else self.empty_state)
        self._update_undo_actions()

    def _update_undo_actions(self):
        doc = self.document
        self.undo_act.setEnabled(doc is not None and doc.can_undo)
        self.redo_act.setEnabled(doc is not None and doc.can_redo)

    def show_tab(self, panel: QWidget):
        self.panel_act.setChecked(True)
        for i in range(self.side_panel.count()):
            if self.side_panel.widget(i).widget() is panel:
                self.side_panel.setCurrentIndex(i)

    def _on_tab_changed(self, _index: int):
        # Leaving a tab ends its picking session and hides its overlays.
        current = self.side_panel.currentWidget().widget()
        self.align_panel.set_active(current is self.align_panel)
        self.mesh_panel.set_active(current is self.mesh_panel)

    # ------------------------------------------------------------ alignment

    def _on_transform_changed(self):
        doc = self.document
        self.viewer.set_transform(doc.transform, doc.current_bounds())
        self.viewer.fit()
        self.info_panel.show_document(doc)
        self.mesh_panel.document_changed()
        self._update_undo_actions()
        self._update_title()

    def _on_mesh_changed(self):
        """The document's mesh was replaced (an edit, undo or redo)."""
        doc = self.document
        self.viewer.replace_mesh(to_polydata(doc.mesh), doc.transform, doc.current_bounds())
        self.info_panel.show_document(doc)
        self.mesh_panel.document_changed()
        self._on_tab_changed(self.side_panel.currentIndex())  # redraw the overlays
        self._update_status_widgets()
        self._update_undo_actions()
        self._update_title()

    def _update_title(self):
        doc = self.document
        if doc is None:
            self.setWindowTitle("MeshShift")
        else:
            self.setWindowTitle(f"{doc.name}{' •' if doc.modified else ''} — MeshShift")

    # -------------------------------------------------------------- projects

    def save_project(self) -> bool:
        if self.document is None:
            return False
        if self.document.project_path is None:
            return self.save_project_as()
        return self._write_project(self.document.project_path)

    def save_project_as(self) -> bool:
        doc = self.document
        if doc is None:
            return False
        default = str(doc.project_path or doc.path.with_suffix(PROJECT_EXTENSION))
        path, _ = QFileDialog.getSaveFileName(self, "Save project", default, PROJECT_FILTER)
        if not path:
            return False
        if not path.lower().endswith(PROJECT_EXTENSION):
            path += PROJECT_EXTENSION
        return self._write_project(Path(path))

    def _write_project(self, path: Path) -> bool:
        try:
            save_project(self.document, path)
        except Exception as exc:
            QMessageBox.critical(self, "Could not save project", str(exc))
            return False
        self._add_recent(self.document.project_path)
        self.info_panel.show_document(self.document)
        self._update_title()
        self.statusBar().showMessage(f"Saved {path}", 5000)
        return True

    def _confirm_discard(self) -> bool:
        """Ask about unsaved changes. Returns False if the user cancels."""
        doc = self.document
        if doc is None or not doc.modified:
            return True
        answer = QMessageBox.question(
            self, "Unsaved changes",
            f"Save the alignment, datum planes and mesh edits of {doc.name} as a project?",
            QMessageBox.Save | QMessageBox.Discard | QMessageBox.Cancel,
            QMessageBox.Save,
        )
        if answer == QMessageBox.Save:
            return self.save_project()
        return answer == QMessageBox.Discard

    def undo(self):
        if self.document is not None and self.document.can_undo and not self.mesh_panel.busy:
            self._after_history(self.document.undo())
            self.statusBar().showMessage("Undo", 2000)

    def redo(self):
        if self.document is not None and self.document.can_redo and not self.mesh_panel.busy:
            self._after_history(self.document.redo())
            self.statusBar().showMessage("Redo", 2000)

    def _after_history(self, mesh_changed: bool):
        if mesh_changed:
            self._on_mesh_changed()
        self._on_transform_changed()

    def export_mesh(self):
        if self.document is None:
            return
        doc = self.document
        suffix = "edited" if doc.is_edited else "aligned"
        default = str(doc.path.with_name(f"{doc.path.stem}_{suffix}.stl"))
        path, selected = QFileDialog.getSaveFileName(
            self, "Export mesh (aligned, with edits)", default,
            "STL binary (*.stl);;STL ASCII (*.stl)")
        if not path:
            return
        file_type = "stl_ascii" if "ASCII" in selected else "stl"
        try:
            doc.aligned_mesh().export(path, file_type=file_type)
        except Exception as exc:
            QMessageBox.critical(self, "Export failed", str(exc))
            return
        self.statusBar().showMessage(f"Exported {path}", 6000)

    # -------------------------------------------------------------- loading

    def open_dialog(self):
        start_dir = self.settings.value("last_dir", str(Path.home()))
        path, _ = QFileDialog.getOpenFileName(self, "Open project or mesh", start_dir,
                                              open_dialog_filter())
        if path:
            self.open_file(path)

    def open_file(self, path: str | Path, mesh_override: str | Path | None = None,
                  confirm: bool = True):
        if self._loading_job is not None:
            self.statusBar().showMessage("Already loading a file…", 3000)
            return
        if confirm and not self._confirm_discard():
            return
        path = Path(path)
        self.settings.setValue("last_dir", str(path.parent))
        self.statusBar().showMessage(f"Loading {path.name}…")
        self.open_act.setEnabled(False)
        self.setCursor(Qt.WaitCursor)

        job = LoadMeshJob(path, self.info_panel.unit(), mesh_override)
        job.signals.loaded.connect(self._on_loaded)
        job.signals.failed.connect(self._on_load_failed)
        job.signals.mesh_missing.connect(self._on_mesh_missing)
        self._loading_job = job
        QThreadPool.globalInstance().start(job)

    def _on_mesh_missing(self, project: str, expected: str):
        self._finish_loading()
        self.statusBar().showMessage("Mesh not found", 5000)
        answer = QMessageBox.question(
            self, "Mesh not found",
            f"The mesh used by this project was not found:\n{expected}\n\n"
            "Do you want to locate it?",
            QMessageBox.Yes | QMessageBox.Cancel, QMessageBox.Yes,
        )
        if answer != QMessageBox.Yes:
            return
        mesh_filter = ";;".join(f"{name} mesh (*{ext})"
                                for ext, name in SUPPORTED_EXTENSIONS.items())
        path, _ = QFileDialog.getOpenFileName(
            self, f"Locate {Path(expected).name}", str(Path(project).parent), mesh_filter)
        if path:
            self.open_file(project, mesh_override=path, confirm=False)

    def _finish_loading(self):
        self._loading_job = None
        self.open_act.setEnabled(True)
        self.unsetCursor()

    def _on_loaded(self, doc: MeshDocument, polydata):
        self._finish_loading()
        self.document = doc
        self._set_mesh_actions_enabled(True)
        self.viewer.show_mesh(polydata, doc.transform, doc.current_bounds())
        self.info_panel.show_document(doc)
        self.align_panel.set_document(doc)
        self.mesh_panel.set_document(doc)
        self._update_title()
        self._add_recent(doc.project_path or doc.path)
        self._update_status_widgets()
        self.statusBar().showMessage(f"Loaded {doc.name}", 5000)
        if doc.project_path is not None and doc.features:
            self.show_tab(self.align_panel)
        if doc.load_warnings:
            QMessageBox.warning(self, "Project loaded with warnings", "\n\n".join(doc.load_warnings))

    def _on_load_failed(self, path: str, message: str):
        self._finish_loading()
        self.statusBar().showMessage("Load failed", 5000)
        QMessageBox.critical(self, "Could not open file", message)
        self._remove_recent(path)

    def close_mesh(self):
        if not self._confirm_discard():
            return
        self.document = None
        self.align_panel.set_document(None)
        self.mesh_panel.set_document(None)
        self.viewer.clear_mesh()
        self.info_panel.clear()
        self._set_mesh_actions_enabled(False)
        self._update_status_widgets()
        self._update_title()

    def _on_unit_changed(self, unit: Unit):
        self.settings.setValue("units/default", unit.key)
        if self.document is not None and self.document.unit != unit:
            self.document.unit = unit
            self.document.modified = True
            self.align_panel.set_document(self.document)  # refresh unit labels
            self.mesh_panel.document_changed()
        self._update_status_widgets()
        self._update_title()

    # --------------------------------------------------------- recent files

    def _recent_files(self) -> list[str]:
        value = self.settings.value("recent_files", [])
        if isinstance(value, str):  # QSettings returns a str for one-item lists
            value = [value]
        return list(value or [])

    def _add_recent(self, path: Path):
        # Absolute paths, one entry per file whatever the case (Windows paths ignore case).
        files, seen = [], set()
        for p in [str(Path(path).resolve()), *self._recent_files()]:
            if os.path.normcase(p) not in seen:
                seen.add(os.path.normcase(p))
                files.append(p)
        self.settings.setValue("recent_files", files[:MAX_RECENT])
        self._rebuild_recent()

    def _remove_recent(self, path: str):
        self.settings.setValue("recent_files", [p for p in self._recent_files() if p != path])
        self._rebuild_recent()

    def _rebuild_recent(self):
        files = self._recent_files()
        self.empty_state.set_recent_files(files)
        self.recent_menu.clear()
        for p in files:
            act = self.recent_menu.addAction(Path(p).name)
            act.setToolTip(p)
            act.triggered.connect(lambda _=False, p=p: self.open_file(p))
        if files:
            self.recent_menu.addSeparator()
            self.recent_menu.addAction("Clear list", self._clear_recent)
        self.recent_menu.setEnabled(bool(files))

    def _clear_recent(self):
        self.settings.setValue("recent_files", [])
        self._rebuild_recent()

    # --------------------------------------------------------------- misc

    def save_screenshot(self):
        default = str(Path(self.settings.value("last_dir", str(Path.home()))) /
                      f"{self.document.path.stem if self.document else 'meshshift'}.png")
        path, _ = QFileDialog.getSaveFileName(self, "Save screenshot", default, "PNG image (*.png)")
        if path:
            self.viewer.screenshot(path)
            self.statusBar().showMessage(f"Saved {path}", 5000)

    def show_about(self):
        QMessageBox.about(
            self,
            "About MeshShift",
            f"<b>MeshShift {__version__}</b><p>Mesh viewer, aligner and mesh editor.</p>"
            "<p>Mouse: left = rotate, middle / Shift+left = pan, wheel / right = zoom.</p>",
        )

    # --------------------------------------------------------- drag & drop

    def dragEnterEvent(self, event):
        urls = event.mimeData().urls()
        if urls and urls[0].isLocalFile() and (is_supported(urls[0].toLocalFile())
                                               or is_project(urls[0].toLocalFile())):
            event.acceptProposedAction()
            self.empty_state.set_drag_active(True)

    def dragLeaveEvent(self, event):
        self.empty_state.set_drag_active(False)

    def dropEvent(self, event):
        self.empty_state.set_drag_active(False)
        urls = event.mimeData().urls()
        if urls:
            self.open_file(urls[0].toLocalFile())

    def closeEvent(self, event):
        if not self._confirm_discard():
            event.ignore()
            return
        self.settings.setValue("window/geometry", self.saveGeometry())
        self.mesh_panel.cancel_job()
        shutdown_workers()
        self.viewer.close()
        super().closeEvent(event)
