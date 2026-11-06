"""Real-app smoke test of the update check: "latest version" on a manual check,
the prompt for a newer release, Skip this version (the start-up check then stays
quiet), and Update now: download with progress, checksum, the window closes and
the installer is started (recorded, not run). GitHub is faked; the dialogs,
the download thread and the checksum check are the real ones. Screenshots go
to tools/shots/update_*.png.

    .venv/Scripts/python tools/smoke_update.py

The __main__ guard matters: the app spawns child processes that import __main__.
"""
import hashlib
import io
import os
import sys
import time
import traceback
from pathlib import Path

os.environ["QT_API"] = "pyside6"
REPO = Path(__file__).resolve().parent.parent
OUT = Path(__file__).parent / "shots"
OUT.mkdir(exist_ok=True)
sys.path.insert(0, str(REPO))
sys.stdout.reconfigure(encoding="utf-8", errors="replace")

INSTALLER = os.urandom(6 * 1024 * 1024)
BASE = "https://github.com/mkulacki/MeshShift/releases/download/v9.0.0/"


class SlowResponse(io.BytesIO):
    """Like a download: a little at a time, so the progress dialog shows."""

    def __init__(self, data: bytes):
        super().__init__(data)
        self.headers = {"Content-Length": str(len(data))}

    def read(self, size=-1):
        time.sleep(0.05)
        return super().read(size)


def main():
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QApplication, QMessageBox, QProgressDialog

    from meshshift.core import update
    from meshshift.ui import updater
    from meshshift.ui.main_window import MainWindow
    from meshshift.ui.theme import apply_theme

    release = update.release_from_json({
        "tag_name": "v9.0.0", "html_url": BASE, "body": "- Installer\n- Update check",
        "assets": [{"name": n, "browser_download_url": BASE + n}
                   for n in ("MeshShift-9.0.0-setup.exe", "MeshShift-9.0.0-setup.exe.sha256")]})
    files = {release.installer_url: INSTALLER,
             release.checksum_url: hashlib.sha256(INSTALLER).hexdigest().encode()}
    answer = {"release": None}
    started = []
    updater.check_for_update = lambda: answer["release"]
    updater.can_self_update = lambda: True
    update._get = lambda url, timeout, accept="": SlowResponse(files[url])
    updater.subprocess.Popen = lambda args, **kw: started.append(args)

    app = QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)  # the update closes the window
    apply_theme(app)
    w = MainWindow()
    w.resize(1300, 850)
    w.show()
    saved = {k: w.settings.value(k) for k in ("update/skipped", "update/check_on_start")}
    w.settings.remove("update/skipped")
    failures = []

    def expect(name: str, ok: bool, detail: str = "") -> None:
        if not ok:
            failures.append(name)
        print(f"{'ok  ' if ok else 'FAIL'} {name} {detail}", flush=True)

    def modal():
        return QApplication.activeModalWidget()

    def shot(name: str, widget) -> None:
        app.processEvents()
        # The dialog over the window, as the user sees it.
        image = w.grab()
        from PySide6.QtGui import QPainter
        painter = QPainter(image)
        dialog = widget.grab()
        painter.drawPixmap((image.width() - dialog.width()) // 2,
                           (image.height() - dialog.height()) // 3, dialog)
        painter.end()
        image.save(str(OUT / f"update_{name}.png"))

    def button(box: QMessageBox, text: str):
        return next(b for b in box.buttons() if b.text() == text)

    def wait_modal(kind, steps=40):
        for _ in range(steps):
            m = modal()
            if isinstance(m, kind):
                return m
            yield
        raise AssertionError(f"no {kind.__name__} appeared")

    def script():
        yield
        expect("menu has the update actions", w.update_act in w.app_menu.actions()
               and w.update_on_start_act.isChecked() == w.updater.check_on_start)

        # Manual check, nothing new.
        w.updater.check(manual=True)
        box = yield from wait_modal(QMessageBox)
        expect("up to date message", "latest version" in box.text(), box.text())
        shot("latest", box)
        box.accept()
        yield

        # A newer release: the prompt.
        answer["release"] = release
        w.updater.check(manual=True)
        box = yield from wait_modal(QMessageBox)
        expect("prompt names the version", "9.0.0" in box.text(), box.text())
        expect("prompt offers update / skip / later",
               {b.text() for b in box.buttons()} >= {"Update now", "Skip this version", "Later"})
        shot("prompt", box)
        button(box, "Skip this version").click()
        yield
        expect("skip is remembered", w.settings.value("update/skipped") == "9.0.0")

        # The automatic check stays quiet about a skipped version...
        w.updater.check()
        for _ in range(10):
            yield
        expect("skipped version: no prompt", modal() is None and w.updater._check is None)

        # ...a manual one asks again: Update now.
        w.updater.check(manual=True)
        box = yield from wait_modal(QMessageBox)
        button(box, "Update now").click()
        progress = yield from wait_modal(QProgressDialog)
        for _ in range(8):
            yield
        expect("download progress shows", 0 < progress.value() < progress.maximum(),
               f"{progress.value()} / {progress.maximum()} kB")
        shot("download", progress)
        for _ in range(100):
            if started:
                break
            yield
        expect("installer started silently", bool(started)
               and started[0][1:] == updater.INSTALLER_ARGS, str(started))
        path = Path(started[0][0]) if started else None
        expect("installer verified and saved", path is not None
               and path.read_bytes() == INSTALLER, str(path))
        expect("window closed for the installer", not w.isVisible())
        if path:
            path.unlink()
        finish()

    def finish():
        for key, value in saved.items():
            if value is None:
                w.settings.remove(key)
            else:
                w.settings.setValue(key, value)
        print("FAILED: " + ", ".join(failures) if failures else "all update steps ok",
              flush=True)
        app.quit()

    steps = script()

    def advance():
        try:
            next(steps)
        except StopIteration:
            return
        except Exception:
            traceback.print_exc()
            failures.append("exception")
            m = modal()
            if m is not None:
                m.close()
            if w.updater._download is not None:
                w.updater._download.cancel()
            finish()
            return
        QTimer.singleShot(100, advance)

    QTimer.singleShot(500, advance)
    app.exec()
    sys.exit(1 if failures else 0)


if __name__ == "__main__":
    main()
