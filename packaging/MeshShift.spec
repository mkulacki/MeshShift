# PyInstaller spec: a self-contained Windows build of MeshShift (Python, Qt
# and VTK included). Build with
#     .venv\Scripts\python packaging\build.py
# which runs PyInstaller with this file and zips the result. One analysis
# (most of the build time) makes both the folder build and, with
# MESHSHIFT_ONEFILE=1, the one-file exe.

import os
from pathlib import Path

from PyInstaller.utils.hooks import collect_submodules

HERE = Path(SPECPATH)
ONEFILE = os.environ.get("MESHSHIFT_ONEFILE") == "1"

datas, binaries = [], []
# Jobs import their functions by name in the child process.
hiddenimports = collect_submodules("meshshift")

a = Analysis(
    [str(HERE / "launcher.py")],
    pathex=[str(HERE.parent)],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    # setuptools / pkg_resources: never imported at run time.
    excludes=["tkinter", "PyQt5", "PyQt6", "IPython", "pytest", "setuptools", "pkg_resources",
              "PySide6.QtWebEngineCore",
              "PySide6.QtWebEngineWidgets", "PySide6.QtQuick", "PySide6.QtQml",
              "PySide6.Qt3DCore", "PySide6.QtMultimedia", "PySide6.QtPdf"],
    noarchive=False,
)
pyz = PYZ(a.pure)

# A folder with MeshShift.exe (fast start).
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name="MeshShift", console=False,
          icon=str(HERE / "meshshift.ico"), upx=False)
coll = COLLECT(exe, a.binaries, a.datas, name="MeshShift", upx=False)
if ONEFILE:  # plus one .exe that unpacks itself on start (slower start); build.py renames it
    onefile = EXE(pyz, a.scripts, a.binaries, a.datas, [], name="MeshShift-onefile",
                  console=False, icon=str(HERE / "meshshift.ico"), upx=False)
