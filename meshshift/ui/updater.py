"""Update check in the background, the prompt, the download with progress, and
handing over to the installer (which closes and restarts the app)."""

from __future__ import annotations

import subprocess
import sys
import tempfile
import threading
from pathlib import Path

from PySide6.QtCore import QObject, QRunnable, QSettings, Qt, QThreadPool, QTimer, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QMessageBox, QProgressDialog, QWidget

from .. import __version__
from ..core.update import (
    DownloadCancelled,
    Release,
    UpdateError,
    check_for_update,
    download_installer,
)

START_DELAY_MS = 3000
MAX_NOTES = 1500
# Inno Setup: no questions, keep the install folder; [Run] restarts the app.
INSTALLER_ARGS = ["/SILENT", "/SUPPRESSMSGBOXES", "/NORESTART"]


def can_self_update() -> bool:
    """Only a frozen (installed) build replaces itself; a source checkout just links."""
    return bool(getattr(sys, "frozen", False)) and sys.platform == "win32"


class CheckSignals(QObject):
    found = Signal(object)  # Release
    up_to_date = Signal()
    failed = Signal(str)


class CheckJob(QRunnable):
    def __init__(self):
        super().__init__()
        self.signals = CheckSignals()

    def run(self) -> None:
        try:
            release = check_for_update()
        except UpdateError as exc:
            self.signals.failed.emit(str(exc))
        else:
            if release is None:
                self.signals.up_to_date.emit()
            else:
                self.signals.found.emit(release)


class DownloadSignals(QObject):
    progress = Signal(int, int)  # bytes done, total (0: unknown)
    finished = Signal(str)  # installer path
    failed = Signal(str)
    cancelled = Signal()


class DownloadJob(QRunnable):
    def __init__(self, release: Release, folder: Path):
        super().__init__()
        self.release = release
        self.folder = folder
        self.signals = DownloadSignals()
        self._cancel = threading.Event()

    def run(self) -> None:
        try:
            path = download_installer(self.release, self.folder, self.signals.progress.emit,
                                      self._cancel.is_set)
        except DownloadCancelled:
            self.signals.cancelled.emit()
        except UpdateError as exc:
            self.signals.failed.emit(str(exc))
        else:
            self.signals.finished.emit(str(path))

    def cancel(self) -> None:
        self._cancel.set()


class Updater(QObject):
    """Owned by the main window. ``check(manual=False)`` runs silently and only
    speaks up when there is something new (and not skipped)."""

    def __init__(self, window: QWidget, settings: QSettings):
        super().__init__(window)
        self.window = window
        self.settings = settings
        self._check: CheckJob | None = None
        self._download: DownloadJob | None = None
        self._manual = False
        self._progress: QProgressDialog | None = None

    @property
    def check_on_start(self) -> bool:
        return self.settings.value("update/check_on_start", True, type=bool)

    def set_check_on_start(self, enabled: bool) -> None:
        self.settings.setValue("update/check_on_start", bool(enabled))

    def check_later(self) -> None:
        """The start-up check: only for an installed build, if enabled."""
        if self.check_on_start and can_self_update():
            QTimer.singleShot(START_DELAY_MS, self.check)

    def check(self, manual: bool = False) -> None:
        if self._check is not None or self._download is not None:
            return
        self._manual = manual
        self._check = CheckJob()
        self._check.signals.found.connect(self._on_found)
        self._check.signals.up_to_date.connect(self._on_up_to_date)
        self._check.signals.failed.connect(self._on_check_failed)
        QThreadPool.globalInstance().start(self._check)

    def _current_check(self) -> bool:
        if self._check is None or self.sender() is not self._check.signals:
            return False
        self._check = None
        return True

    def _on_up_to_date(self) -> None:
        if self._current_check() and self._manual:
            QMessageBox.information(self.window, "Check for updates",
                                    f"MeshShift {__version__} is the latest version.")

    def _on_check_failed(self, message: str) -> None:
        if self._current_check() and self._manual:
            QMessageBox.warning(self.window, "Check for updates",
                                f"Couldn't check for updates: {message}")

    def _on_found(self, release: Release) -> None:
        if not self._current_check():
            return
        if not self._manual and self.settings.value("update/skipped") == release.version:
            return
        notes = release.notes.strip()
        if len(notes) > MAX_NOTES:
            notes = notes[:MAX_NOTES].rstrip() + " …"
        box = QMessageBox(self.window)
        box.setIcon(QMessageBox.Information)
        box.setWindowTitle("Update available")
        box.setText(f"<b>MeshShift {release.version}</b> is available "
                    f"(you have {__version__}).")
        if notes:
            box.setDetailedText(notes)
        installable = can_self_update() and release.installer_url is not None
        if installable:
            box.setInformativeText("Download and install it now? MeshShift closes and "
                                   "restarts when the update is installed.")
            primary = box.addButton("Update now", QMessageBox.AcceptRole)
        else:
            primary = box.addButton("Open the release page", QMessageBox.AcceptRole)
        skip = box.addButton("Skip this version", QMessageBox.DestructiveRole)
        box.addButton("Later", QMessageBox.RejectRole)
        box.setDefaultButton(primary)
        box.exec()
        clicked = box.clickedButton()
        if clicked is skip:
            self.settings.setValue("update/skipped", release.version)
        elif clicked is primary:
            if installable:
                self._start_download(release)
            else:
                QDesktopServices.openUrl(QUrl(release.page))

    # ------------------------------------------------------------ download

    def _start_download(self, release: Release) -> None:
        folder = Path(tempfile.gettempdir()) / "MeshShift-update"
        self._download = DownloadJob(release, folder)
        s = self._download.signals
        s.progress.connect(self._on_progress)
        s.finished.connect(self._on_downloaded)
        s.failed.connect(self._on_download_failed)
        s.cancelled.connect(self._on_download_cancelled)
        self._progress = QProgressDialog(f"Downloading MeshShift {release.version}…",
                                         "Cancel", 0, 0, self.window)
        self._progress.setWindowTitle("Update")
        self._progress.setWindowModality(Qt.WindowModal)
        self._progress.setMinimumWidth(420)
        self._progress.setMinimumDuration(0)
        self._progress.setAutoClose(False)
        self._progress.setAutoReset(False)
        self._progress.canceled.connect(self._download.cancel)
        self._progress.show()
        QThreadPool.globalInstance().start(self._download)

    def _current_download(self) -> bool:
        return self._download is not None and self.sender() is self._download.signals

    def _on_progress(self, done: int, total: int) -> None:
        if self._current_download() and self._progress is not None:
            mb = 1024 * 1024
            if total:
                self._progress.setMaximum(total // 1024)
                self._progress.setValue(done // 1024)
            self._progress.setLabelText(
                f"Downloading MeshShift {self._download.release.version}… "
                f"{done / mb:.0f}" + (f" of {total / mb:.0f} MB" if total else " MB"))

    def _end_download(self) -> None:
        self._download = None
        if self._progress is not None:
            self._progress.close()
            self._progress.deleteLater()
            self._progress = None

    def _on_download_failed(self, message: str) -> None:
        if self._current_download():
            self._end_download()
            QMessageBox.warning(self.window, "Update", f"The update failed: {message}")

    def _on_download_cancelled(self) -> None:
        if self._current_download():
            self._end_download()

    def _on_downloaded(self, path: str) -> None:
        if not self._current_download():
            return
        self._end_download()
        # Close first (asks about unsaved changes); the installer replaces the files.
        if not self.window.close():
            QMessageBox.information(self.window, "Update",
                                    f"The update is downloaded; run it when you're ready:\n{path}")
            return
        flags = subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP
        subprocess.Popen([path, *INSTALLER_ARGS], creationflags=flags, close_fds=True)
