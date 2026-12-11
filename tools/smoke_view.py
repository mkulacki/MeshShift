"""Real-app smoke test of the view cube: hover and click its faces, edges and
corners, check where the camera ends up, and that the standard view
shortcuts agree. Screenshots go to tools/shots/view_*.png.

    .venv/Scripts/python tools/smoke_view.py [scan.stl]   # default: a box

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

    if len(sys.argv) > 1:
        mesh_path = Path(sys.argv[1])
    else:
        mesh_path = OUT / "view_box.stl"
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
    cube = v._view_cube
    failures = []

    def expect(name: str, ok: bool, detail: str = "") -> None:
        if not ok:
            failures.append(name)
        print(f"{'ok  ' if ok else 'FAIL'} {name} {detail}", flush=True)

    def shot(name: str) -> None:
        app.processEvents()
        v.render()
        w.grab().save(str(OUT / f"view_{name}.png"))

    def looking_from() -> np.ndarray:
        cam = v.renderer.GetActiveCamera()
        d = np.array(cam.GetPosition()) - np.array(cam.GetFocalPoint())
        return d / np.linalg.norm(d)

    def screen_of(region) -> tuple[int, int] | None:
        """Display position of the visible centre of ``region`` on the cube."""
        r = cube.renderer
        ids = np.nonzero((cube._regions == region).all(axis=1))[0]
        centre = cube._mesh.extract_cells(ids).center
        r.SetWorldPoint(*centre, 1.0)
        r.WorldToDisplay()
        x, y, _ = r.GetDisplayPoint()
        return int(round(x)), int(round(y))

    def click_at(x: int, y: int):
        iren = v.iren.interactor
        iren.SetEventPosition(x, y)
        v._on_mouse_move()
        v._on_left_press()
        v._on_left_release()

    def script():
        w.open_file(str(mesh_path), confirm=False)
        while w._loading_job is not None:
            yield
        yield
        iso = np.array([1, -1, 1]) / np.sqrt(3)
        expect("opens in front-right-top isometric", np.allclose(looking_from(), iso, atol=1e-6),
               f"{looking_from().round(3)}")
        shot("iso")

        # Hover lights up the face under the pointer.
        x, y = screen_of((0, 0, 1))
        v.iren.interactor.SetEventPosition(x, y)
        v._on_mouse_move()
        expect("hover on TOP", cube._hover == (0, 0, 1), f"{cube._hover}")
        shot("hover_top")

        for region in [(0, 0, 1), (0, -1, 0), (0, 1, 0), (1, 0, 0), (1, -1, 0),
                       (1, -1, 1), (0, 0, -1), (-1, 1, -1), (0, -1, 0)]:
            target = np.array(region, float) / np.linalg.norm(region)
            # Click it where the cube shows it now; if it faces away, go there first.
            x, y = screen_of(region)
            if cube.region_at(x, y) != region:
                v.set_view(region, animate=False)
                x, y = screen_of(region)
            click_at(x, y)
            for _ in range(5):  # the turn takes 0.25 s
                yield
            expect(f"click {region}", np.allclose(looking_from(), target, atol=1e-6),
                   f"{looking_from().round(3)}")
            if region in ((0, 0, 1), (1, -1, 1), (0, 0, -1)):
                shot(f"{'_'.join(str(c) for c in region)}")

        # Shortcuts / menu go the same way.
        for act, region in zip(w.view_acts, [(1, -1, 1), (0, -1, 0), (0, 1, 0), (1, 0, 0),
                                              (-1, 0, 0), (0, 0, 1), (0, 0, -1)]):
            act.trigger()
            for _ in range(3):
                yield
            target = np.array(region, float) / np.linalg.norm(region)
            expect(f"{act.text()} view", np.allclose(looking_from(), target, atol=1e-6))

        # A click on the cube in pick mode turns the view and picks nothing.
        picked = []
        v.set_pick_callback(lambda face, point: picked.append(face))
        v.set_view((0, -1, 0), animate=False)
        click_at(*screen_of((0, -1, 0)))
        v.set_pick_callback(None)
        expect("cube click doesn't pick the mesh", not picked)
        print("FAILED: " + ", ".join(failures) if failures else "all view steps ok", flush=True)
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
            app.quit()
            return
        QTimer.singleShot(150, advance)

    QTimer.singleShot(500, advance)
    app.exec()
    sys.exit(1 if failures else 0)


if __name__ == "__main__":
    main()
