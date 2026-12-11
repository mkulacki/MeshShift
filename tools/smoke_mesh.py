"""Real-app smoke test of the Mesh tab: reduce, undo / redo, flatten a plane,
smooth the whole mesh and a brushed area, save the project and open it
again. Prints each step's numbers and saves screenshots to tools/shots/.

    .venv/Scripts/python tools/smoke_mesh.py [scan.stl]   # default: a noisy box

The __main__ guard matters: the app spawns child processes that import __main__.
"""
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


def noisy_box(path: Path) -> None:
    import numpy as np
    import trimesh

    box = trimesh.creation.box(extents=(60, 40, 20))
    for _ in range(6):
        box = box.subdivide()
    rng = np.random.default_rng(1)
    noise = rng.normal(0, 0.05, len(box.vertices))[:, None] * box.vertex_normals
    trimesh.Trimesh(box.vertices + noise, box.faces).export(path)


def main():
    import numpy as np

    if len(sys.argv) > 1:
        mesh_path = Path(sys.argv[1])
    else:
        mesh_path = OUT / "noisy_box.stl"
        noisy_box(mesh_path)

    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QApplication

    from meshshift.ui.main_window import MainWindow
    from meshshift.ui.theme import apply_theme

    app = QApplication(sys.argv)
    app.setApplicationName("MeshShift")
    app.setOrganizationName("MeshShift-smoke")  # keep the user's settings untouched
    apply_theme(app)
    w = MainWindow()
    w.resize(1500, 950)
    w.show()
    failures = []
    panel = w.mesh_panel

    def expect(name: str, ok: bool, detail: str = "") -> None:
        if not ok:
            failures.append(name)
        print(f"{'ok  ' if ok else 'FAIL'} {name} {detail}", flush=True)

    def shot(name: str) -> None:
        app.processEvents()
        w.viewer.render()
        w.grab().save(str(OUT / f"mesh_{name}.png"))

    def wait_job():
        start = time.perf_counter()
        while panel.busy:
            yield
        return time.perf_counter() - start

    def triangles() -> int:
        return len(w.document.mesh.faces)

    def click(face: int):
        """What a click on ``face`` reports: the face and its centre in world coordinates."""
        doc = w.document
        centre = doc.mesh.triangles_center[face]
        world = doc.transform[:3, :3] @ centre + doc.transform[:3, 3]
        panel._on_pick(face, world)

    def script():
        w.open_file(str(mesh_path), confirm=False)
        while w._loading_job is not None:
            yield
        yield
        w.show_tab(panel)
        w.mode_acts[next(iter(w.mode_acts))].trigger()
        yield
        start = triangles()
        print(f"opened {mesh_path.name}: {start:,} triangles", flush=True)
        shot("opened")

        # Reduce: 25 % target capped by the deviation limit.
        panel.target_spin.setValue(25)
        panel.error_spin.setValue(0.02)
        panel.reduce_btn.click()
        yield
        expect("reduce runs in the background", panel.busy and panel.job_box.isVisible())
        seconds = yield from wait_job()
        reduced = triangles()
        expect("reduce", reduced < start, f"{start:,} -> {reduced:,} in {seconds:.1f} s; "
               f"{panel.reduce_result.text()}")
        expect("info and status follow", f"{reduced:,}" in w.status_tris.text())
        w.viewer.set_display_mode(next(m for m in w.mode_acts if "edges" in m.value.lower()))
        shot("reduced")

        w.undo()
        yield
        expect("undo brings the scan back", triangles() == start)
        w.redo()
        yield
        expect("redo", triangles() == reduced)

        # Flatten: click the largest face pointing up (top of the box / a flat area).
        mesh = w.document.mesh
        up = np.nonzero(mesh.face_normals[:, 2] > 0.95)[0]
        seed = int(up[np.argmax(mesh.area_faces[up])]) if len(up) else 0
        panel.mode_group.button(0).click()
        panel.pick_btn.setChecked(True)
        click(seed)
        yield
        expect("flatten selection", panel._plane is not None,
               panel.selection_status.text())
        panel.flat_slider.setValue(123)
        expect("slider sets the tolerance in tenths", abs(panel.flat_tol.value() - 12.3) < 1e-9,
               f"{panel.flat_tol.value()}")
        panel.flat_tol.setValue(10.0)
        expect("spin moves the slider", panel.flat_slider.value() == 100)
        for _ in range(30):  # the debounced regrow
            yield
        expect("still selected after the tolerance change", panel._plane is not None)
        shot("flatten_pick")
        before = w.document.mesh.vertices.copy()
        panel.apply_btn.click()
        yield
        yield from wait_job()
        moved = np.linalg.norm(w.document.mesh.vertices - before, axis=1)
        expect("flatten", moved.max() > 0, panel.smooth_result.text())
        expect("selection cleared after flatten",
               panel._plane is None and len(panel._selection) == 0)
        shot("flattened")

        # Smooth the whole mesh, then a brushed area.
        panel.mode_group.button(1).click()
        panel.area_combo.setCurrentIndex(0)
        panel.apply_btn.click()
        yield
        seconds = yield from wait_job()
        expect("smooth whole mesh", "Smoothed" in panel.smooth_result.text(),
               f"{panel.smooth_result.text()} ({seconds:.1f} s)")
        shot("smoothed")
        panel.area_combo.setCurrentIndex(1)
        panel.radius_spin.setValue(float(np.linalg.norm(mesh.extents)) * 0.1)
        panel.pick_btn.setChecked(True)
        click(seed)
        yield
        expect("brush selection", len(panel._selection) > 0, panel.selection_status.text())
        shot("brush")
        panel.apply_btn.click()
        yield
        yield from wait_job()
        expect("smooth brushed area", "Smoothed" in panel.smooth_result.text(),
               panel.smooth_result.text())

        # Save the project: the edited mesh goes next to it.
        project = OUT / "smoke_mesh.meshshift"
        edited = triangles()
        expect("save project", w._write_project(project))
        expect("edited mesh saved", (OUT / "smoke_mesh_mesh.stl").exists()
               and not w.document.is_edited)
        w.document.modified = False
        w.open_file(str(project), confirm=False)
        while w._loading_job is not None:
            yield
        yield
        expect("project reopens with the edits", triangles() == edited, f"{triangles():,}")
        shot("reopened")
        w.document.modified = False
        print("FAILED: " + ", ".join(failures) if failures else "all mesh steps ok", flush=True)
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
            panel.cancel_job()
            app.quit()  # don't leave the app waiting for a dead script
            return
        QTimer.singleShot(150, advance)

    QTimer.singleShot(500, advance)
    app.exec()
    sys.exit(1 if failures else 0)


if __name__ == "__main__":
    main()
