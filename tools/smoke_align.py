"""Real-app smoke test of the Align tab's mid-plane: pick two opposite regions
(after a rotation, so picks go world -> file coordinates), undo, a non-parallel
pair, and the mid-plane of two planes selected in the list. Screenshots go to
tools/shots/align_*.png.

    .venv/Scripts/python tools/smoke_align.py

The __main__ guard matters: the app spawns child processes that import __main__.
"""
import os
import sys
import traceback
from pathlib import Path

os.environ["QT_API"] = "pyside6"
REPO = Path(__file__).resolve().parent.parent
OUT = Path(__file__).parent / "shots"
OUT.mkdir(exist_ok=True)
sys.path.insert(0, str(REPO))
sys.stdout.reconfigure(encoding="utf-8", errors="replace")


def main():
    import numpy as np
    import trimesh

    mesh_path = OUT / "align_box.stl"
    trimesh.creation.box(extents=(60, 40, 20)).export(mesh_path)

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
    v = w.viewer
    panel = w.align_panel
    failures = []

    def expect(name: str, ok: bool, detail: str = "") -> None:
        if not ok:
            failures.append(name)
        print(f"{'ok  ' if ok else 'FAIL'} {name} {detail}", flush=True)

    def shot(name: str) -> None:
        for _ in range(3):  # let the side panel's layout catch up
            app.processEvents()
        v.render()
        w.grab().save(str(OUT / f"align_{name}.png"))

    def pick_side(direction, which=0):
        """Click the ``which``-th face of the box side facing ``direction``
        (file coordinates) where it is now in the world."""
        mesh, doc = w.document.mesh, w.document
        face = int(np.nonzero(mesh.face_normals @ np.asarray(direction, float) > 0.99)[0][which])
        centre = mesh.triangles_center[face]
        world = (doc.transform @ np.append(centre, 1.0))[:3]
        v._pick_callback(face, world)

    def script():
        w.open_file(str(mesh_path), confirm=False)
        while w._loading_job is not None:
            yield
        yield
        w.show_tab(panel)
        panel._rotate(30)  # picks must go through doc.to_original
        yield

        # Two opposite regions -> the mid-plane between them.
        panel.mid_btn.click()
        expect("mid-plane starts picking", panel._pick_mode == "mid")
        pick_side([0, -1, 0])
        expect("first click is side A", len(panel._side_faces[0]) == 2
               and not len(panel._side_faces[1]))
        pick_side([0, -1, 0], 1)
        expect("click on A's region stays on A", not len(panel._side_faces[1]))
        expect("no plane with one side", not panel.create_btn.isEnabled())
        shot("mid_side_a")
        pick_side([0, 1, 0])
        expect("next click off A is side B", len(panel._side_faces[1]) == 2)
        p = panel._preview
        expect("preview gap 40", p is not None and abs(p.gap - 40) < 1e-6,
               panel.pick_status.text())
        expect("preview normal is Y in the file", p is not None and abs(abs(p.normal[1]) - 1) < 1e-9)
        expect("preview through the centre", p is not None and abs(p.offset()) < 1e-9)
        shot("mid_preview")
        panel._undo_pick()
        expect("undo removes side B", not len(panel._side_faces[1])
               and not panel.create_btn.isEnabled())
        pick_side([0, 1, 0], 1)
        expect("redo side B", panel.create_btn.isEnabled())
        panel.create_btn.click()
        yield
        mid = w.document.feature_named("Mid 1")
        expect("Mid 1 created", mid is not None and mid.kind == "mid-plane"
               and len(mid.faces) == 4)
        expect("picking ended", panel._pick_mode is None and not panel.pick_box.isVisible())
        shot("mid_created")

        # Non-parallel sides: an error, nothing to create.
        panel.feature_list.clearSelection()
        panel.mid_btn.click()
        pick_side([1, 0, 0])
        pick_side([0, 0, 1])
        expect("non-parallel is refused", not panel.create_btn.isEnabled()
               and "parallel" in panel.pick_error.text(), panel.pick_error.text())
        shot("mid_not_parallel")
        panel.cancel_pick()

        # Two planes in the list -> their mid-plane, no picking.
        for direction in ([0, 0, 1], [0, 0, -1]):
            panel.start_pick("region")
            pick_side(direction)
            panel.finish_pick()
            yield
        panel.feature_list.clearSelection()
        for row in (1, 2):
            panel.feature_list.item(row).setSelected(True)
        panel.mid_btn.click()
        yield
        mid2 = w.document.feature_named("Mid 2")
        expect("Mid 2 from the list", mid2 is not None and abs(mid2.plane.gap - 20) < 1e-6
               and panel._pick_mode is None)
        shot("mid_from_list")
        print("FAILED: " + ", ".join(failures) if failures else "all align steps ok", flush=True)
        w.document.modified = False  # no "Unsaved changes" dialog on quit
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
            panel.cancel_pick()
            if w.document is not None:
                w.document.modified = False
            app.quit()
            return
        QTimer.singleShot(150, advance)

    QTimer.singleShot(500, advance)
    app.exec()
    sys.exit(1 if failures else 0)


if __name__ == "__main__":
    main()
