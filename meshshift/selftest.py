"""``MeshShift --self-test [report.txt]``: checks an installed or frozen
build without clicking. Opens the main window off screen, then reduces and
smooths a sphere in a child process (as the Mesh tab does). Prints one line
per check (and writes them to ``report.txt`` if
given: a windowed .exe has no console); exit code 0 when all pass."""

from __future__ import annotations

import os
import sys
import time
from pathlib import Path


def run(report: str | None = None) -> int:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    failures = 0
    lines: list[str] = []

    def say(text: str) -> None:
        lines.append(text)
        if sys.stdout is not None:
            print(text, flush=True)
        if report:
            Path(report).write_text("\n".join(lines) + "\n", encoding="utf-8")

    def check(name: str, ok: bool, detail: str = "") -> None:
        nonlocal failures
        failures += not ok
        say(f"{'ok  ' if ok else 'FAIL'} {name} {detail}")

    start = time.perf_counter()
    try:
        from PySide6.QtWidgets import QApplication

        from .ui.main_window import MainWindow

        app = QApplication.instance() or QApplication(sys.argv[:1])
        app.setApplicationName("MeshShift")
        app.setOrganizationName("MeshShift")
        window = MainWindow()
        window.show()
        app.processEvents()
        check("main window", True, f"({time.perf_counter() - start:.1f} s)")
        window.close()
    except Exception as exc:  # report and go on with the mesh checks
        check("main window", False, repr(exc))

    import trimesh

    from .core.mesh.jobs import reduce_mesh, smooth_mesh
    from .core.process import ProcessJob, shutdown_workers

    sphere = trimesh.creation.icosphere(subdivisions=4, radius=10.0)
    try:
        reduced = ProcessJob(reduce_mesh, vertices=sphere.vertices, faces=sphere.faces,
                             target_faces=1000, max_error=0.05).run()
        check("reduce in a child process",
              len(reduced.faces) < len(sphere.faces) and reduced.deviation.max <= 0.05,
              f"{len(sphere.faces):,} -> {len(reduced.faces):,} triangles, "
              f"max deviation {reduced.deviation.max:.4f}")
        smoothed = ProcessJob(smooth_mesh, vertices=sphere.vertices, faces=sphere.faces,
                              strength=3).run()
        check("smooth in a child process", smoothed.stats.watertight,
              f"max move {smoothed.max_move:.4f}")
    except Exception as exc:
        check("mesh jobs", False, repr(exc))
    finally:
        shutdown_workers()
    say(f"{'passed' if not failures else f'{failures} failed'} in "
        f"{time.perf_counter() - start:.1f} s")
    return 1 if failures else 0
