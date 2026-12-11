"""Recent files: absolute paths, one entry per file whatever the case."""

import os
from pathlib import Path
from types import SimpleNamespace

from PySide6.QtCore import QSettings

from meshshift.ui.main_window import MainWindow


def test_add_recent_resolves_and_dedupes(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    settings = QSettings(str(tmp_path / "s.ini"), QSettings.IniFormat)
    win = SimpleNamespace(settings=settings, _rebuild_recent=lambda: None)
    win._recent_files = lambda: MainWindow._recent_files(win)
    full = str(tmp_path / "a.stl")
    settings.setValue("recent_files", [full.upper(), str(tmp_path / "b.stl")])

    MainWindow._add_recent(win, Path("a.stl"))  # relative, as from the command line

    files = win._recent_files()
    assert files[0] == str(Path(full).resolve())
    assert [os.path.normcase(p) for p in files].count(os.path.normcase(full)) == 1
    assert len(files) == 2
