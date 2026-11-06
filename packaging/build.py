"""Build the Windows release: ``dist/MeshShift-<version>-windows.zip`` (a
folder with MeshShift.exe), with ``--onefile`` also ``dist/MeshShift-<version>.exe``,
and with ``--installer`` ``dist/MeshShift-<version>-setup.exe`` plus its
``.sha256`` (Inno Setup 6; the in-app update downloads these two).
Each build is checked with ``MeshShift.exe --self-test`` before it counts.

    .venv\\Scripts\\python packaging\\build.py [--onefile] [--installer] [--dist FOLDER]

One PyInstaller run makes both builds (the analysis is most of the time);
the self-tests then run in parallel, while the folder is zipped.
"""

import hashlib
import os
import shutil
import subprocess
import sys
import tempfile
import time
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from meshshift import __version__  # noqa: E402


def pyinstaller(dist: Path, onefile: bool) -> None:
    env = dict(os.environ, MESHSHIFT_ONEFILE="1" if onefile else "0")
    subprocess.run([sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean",
                    "--distpath", str(dist), "--workpath", str(ROOT / "build"),
                    str(ROOT / "packaging" / "MeshShift.spec")], check=True, env=env)


def self_test(exe: Path) -> str:
    """The self-test report; raises SystemExit if it failed."""
    with tempfile.TemporaryDirectory() as folder:
        report = Path(folder) / "report.txt"
        code = subprocess.run([str(exe), "--self-test", str(report)], timeout=600).returncode
        text = report.read_text(encoding="utf-8") if report.exists() else "(no report)"
    if code != 0:
        raise SystemExit(f"{text}\nself-test of {exe.name} failed (exit code {code})")
    return text


def find_iscc() -> Path:
    candidates = [os.environ.get("ISCC"), shutil.which("ISCC")]
    for base in (os.environ.get("ProgramFiles(x86)"), os.environ.get("ProgramFiles"),
                 os.path.join(os.environ.get("LOCALAPPDATA", ""), "Programs")):
        if base:
            candidates.append(os.path.join(base, "Inno Setup 6", "ISCC.exe"))
    for c in candidates:
        if c and Path(c).is_file():
            return Path(c)
    raise SystemExit("Inno Setup 6 not found (winget install JRSoftware.InnoSetup, "
                     "or set ISCC to ISCC.exe)")


def installer(dist: Path) -> Path:
    """The setup .exe from the (checked) folder build, and its checksum file."""
    subprocess.run([str(find_iscc()), "/Q", f"/DAppVersion={__version__}",
                    f"/DSourceDir={dist / 'MeshShift'}", f"/DOutputDir={dist}",
                    str(ROOT / "packaging" / "MeshShift.iss")], check=True)
    setup = dist / f"MeshShift-{__version__}-setup.exe"
    digest = hashlib.sha256(setup.read_bytes()).hexdigest()
    Path(f"{setup}.sha256").write_text(f"{digest}  {setup.name}\n", encoding="ascii")
    return setup


def zip_folder(dist: Path, name: str, archive: Path) -> None:
    files = sorted(p for p in (dist / name).rglob("*") if p.is_file())
    partial = archive.with_suffix(".zip.part")
    with zipfile.ZipFile(partial, "w", zipfile.ZIP_DEFLATED) as z:
        for path in files:
            z.write(path, path.relative_to(dist))
    partial.replace(archive)


def main() -> None:
    args = sys.argv[1:]
    onefile = "--onefile" in args
    with_installer = "--installer" in args
    if with_installer:
        find_iscc()  # fail before the long PyInstaller run
    dist = Path(args[args.index("--dist") + 1]).resolve() if "--dist" in args else ROOT / "dist"
    start = time.perf_counter()
    pyinstaller(dist, onefile)
    built = time.perf_counter()
    archive = dist / f"MeshShift-{__version__}-windows.zip"
    exe = dist / f"MeshShift-{__version__}.exe"
    if onefile:
        exe.unlink(missing_ok=True)
        (dist / "MeshShift-onefile.exe").rename(exe)
    with ThreadPoolExecutor() as pool:
        jobs = {"folder": pool.submit(self_test, dist / "MeshShift" / "MeshShift.exe"),
                "zip": pool.submit(zip_folder, dist, "MeshShift", archive)}
        if onefile:
            jobs["one-file"] = pool.submit(self_test, exe)
        failed = []
        for name, job in jobs.items():
            try:
                text = job.result()
            except SystemExit as exc:
                failed.append(name)
                text = str(exc)
            if text:
                print(f"--- self-test, {name} build\n{text}")
    if failed:
        archive.unlink(missing_ok=True)  # never leave an unchecked build behind
        exe.unlink(missing_ok=True)
        raise SystemExit(f"self-test failed: {', '.join(failed)}")
    print("wrote", archive)
    if onefile:
        print("wrote", exe)
    if with_installer:
        print("wrote", installer(dist))
    end = time.perf_counter()
    print(f"PyInstaller {built - start:.0f} s, checks, zip and installer {end - built:.0f} s")


if __name__ == "__main__":
    main()
