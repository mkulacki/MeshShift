# MeshShift: working notes

Python desktop app (PySide6 + PyVista/VTK + trimesh): view STL meshes, align them, edit
them (reduce triangles, flatten planes, smooth). Read first: [HANDOVER.md](HANDOVER.md)
(state, setup, next steps), [PLAN.md](PLAN.md) (iterations; **Iteration 5, mesh tools in
the Mesh tab, is the current direction**), [README.md](README.md) (user docs).

The mesh → CAD work (CAD tab, Iteration 3; Model tab, Iteration 4 up to F5) was removed from
`main` on 2026-11-02 at the owner's request. It lives on branch **`model-tab-f5`** (code,
tests, smoke scripts, and this file's OCCT / sketch-solver gotchas), local only: the repo is
public (MIT) and `main`'s history restarted on 2026-11-04 without it.

## Environment and conventions (from the project owner)

- Windows, Python 3.12 venv in `.venv`; always use `.venv/Scripts/python`. New machine:
  `py -3.12 -m venv .venv`, then `.venv/Scripts/python -m pip install -e ".[dev]"`.
- Tests: `.venv/Scripts/python -m pytest` (65 tests, ~3 s, pytest-xdist with at most 4
  processes: more ran the machine out of memory; BLAS single-threaded in
  `tests/conftest.py`). `--run-slow` adds real-scan tests (`scans/`); `-n0` runs serially.
  App: `.venv/Scripts/python -m meshshift [file]`.
- `meshshift/core/` is pure logic (no Qt); `meshshift/ui/` is the thin Qt layer.
- Never modify `MeshDocument.mesh` in place. Alignment is `MeshDocument.transform`; an edit
  builds a new mesh (file coordinates) and calls `doc.replace_mesh(mesh, text, stats)`.
  Undo / redo restore (transform, mesh, stats, edits) together.
- UI: dark theme in `ui/theme.py`, qtawesome `mdi6.*` icons, card-based side-panel tabs
  (Info, Align, Mesh).
- Long work runs in the background with progress and cancel; the UI must never freeze.
- Verify every feature with unit tests **plus a real-app smoke test with screenshots**
  (`tools/smoke_*.py`, output in `tools/shots/`, git-ignored). Look at the PNGs.
- **Commit only when the owner asks.**

## Code map

```
core/document.py       MeshDocument: mesh, unit, transform, datum features, edits, undo/redo
                       (MAX_UNDO states, each holding its mesh); is_edited, mesh_saved_as
core/project.py        .meshshift JSON: links the mesh; an edited mesh is written next to the
                       project as <project>_mesh.stl first; old CAD keys are ignored
core/align.py          planes, grow_planar_region, 3-2-1 alignment transforms
core/process.py        ProcessJob: a function in a spawned worker; a healthy worker stays as
                       the warm spare (prewarm()), cancelled ones are killed
core/progress.py       Progress(callback).sub(a, b)
core/update.py         GitHub latest release -> Release; download_installer (SHA-256 checked,
                       GitHub download URLs only)
core/mesh/
  decimate.py          quadric edge collapse in vectorised passes: unweighted plane quadrics
                       (+ boundary planes), candidates {optimum, ends, midpoint}, cheaper half
                       of the edges per pass, independent set by rank (random tie-break),
                       retried rounds, link condition, flip / needle check; max_error also
                       checks every original vertex against the new triangles (_Tracked)
  smooth.py            movable_vertices (selection minus its rim and open boundaries);
                       flatten onto a plane; smooth = bilateral normal filter + Sun et al.
                       vertex update; planar_patch (normals, then distance to the plane);
                       faces_near (brush)
  jobs.py              worker jobs reduce_mesh / smooth_mesh / flatten_mesh: results carry the
                       measured deviation (VTK implicit distance) and the new MeshStats
ui/mesh_panel.py       Mesh tab: Reduce card, Smooth card (Flatten plane / Smooth area with
                       whole mesh or brush), job box with progress and Cancel
ui/align_panel.py      Align tab; ui/workers.py LoadMeshJob, ProcessRunner (ProcessJob → signals)
ui/viewer.py           mesh actor (replace_mesh keeps the camera), overlays, pick callback;
                       set_view(direction) = every standard view, animated
ui/updater.py          Updater: start-up / manual check, prompt (Update now / Skip / Later),
                       download with progress, close window, run setup /SILENT
ui/view_cube.py        clickable chamfered cube (26 directions) in its own layer-1 renderer
tools/smoke_mesh.py    Mesh tab run: reduce, undo/redo, flatten, smooth, brush, save + reopen
tools/smoke_view.py    view cube: hover, clicks on faces / edges / corners, view shortcuts
tools/smoke_align.py   Align tab mid-plane: pick two sides, undo, non-parallel, from the list
tools/smoke_update.py  update flow with GitHub faked: prompt, skip, download, installer hand-off
packaging/             PyInstaller: build.py (zip, --onefile, --installer, --self-test, --dist DIR);
                       MeshShift.iss: Inno Setup, per user, fixed AppId, file associations
```

## Gotchas (learned the hard way)

**Processes and Qt**
- Mesh jobs run in a `multiprocessing` *spawn* child (`ProcessJob`), not a thread: the
  Python glue between NumPy calls holds the GIL and the UI stutters. Cancel = kill. Spawn +
  imports cost ~0.7 s: hence the warm worker. A worker imports code once: after editing
  `core/`, a running app or smoke script still runs the old code.
- Spawn re-imports `__main__`: every entry script needs `if __name__ == "__main__"`
  (`meshshift/__main__.py` also has `freeze_support()`).
- Connect worker signals to **bound methods** of QObjects (lambdas run in the worker
  thread); ignore late signals via `self.sender() is self._runner.signals`. Don't
  monkeypatch slot methods in smoke scripts (same problem: hang).
- Don't connect a widget's signals to a `Signal` of a QObject subclass before its
  `super().__init__`; don't refill a QListWidget from its own `itemChanged` (defer with
  `QTimer.singleShot(0, ...)`); `QComboBox.findData` doesn't match tuples: store strings.
- Side panel: the content's minimum width must fit the panel (no horizontal scroll): give
  spin boxes a fixed width and put long labels on their own row. A `QStackedWidget` takes
  its tallest page's height: show / hide pages instead.
- Smoke scripts: reconfigure stdout to UTF-8 (cp1250 when redirected), quit the app on a
  script exception and cancel a running panel job first (else it waits forever);
  screenshots with `QWidget.grab()`.
- Bash heredocs with long Python patches sometimes fail to parse here: use a scratch file.
- `import vtk` loads every VTK module (minutes, looked like a hang): import from
  `vtkmodules.*`.

**Decimation**
- VTK's `vtkQuadricDecimation` and `vtkDecimatePro` don't keep an error bound (a 0.01
  absolute error came out as 0.37 on a scan, boundary corners cut off): hence our own.
- A quadric bounds the new vertex, not the removed points: track the original vertices
  per current vertex, or the error drifts over passes.
- Independent sets by "cheapest in the neighbourhood": break ties at random (index order
  follows the mesh and leaves few local minima); drop failed edges and the neighbours of
  accepted collapses from the pool and pick again, else the same blocked edges win forever.
- Midpoint regularisation moves vertices off creases: also try both ends and keep the
  cheapest.

**Geometry on scans**
- A scan's noise: measure it along the neighbourhood's mean normal; test normals *signed*
  (scans have flipped folds).
- Growing a plane by normals on a noisy scan leaves holes whose rims can't move; regrow by
  distance to the fitted plane.
- CAD STLs: a flat face has no interior vertices (all on its rim), and no vertices along
  edges: use face centroids / points sampled on triangles.
- Test meshes for "scans" must follow the true surface (subdivide / sample, then noise);
  noise on a coarse tessellation fails like no real scan.
- Speed: `np.unique(axis=0)` on millions of rows is slow: encode rows as one int64 key;
  `np.cross` on single 3-vectors is slow in hot loops; batched `np.linalg.solve` on 3×3
  is slower than Cramer's rule.

**Data and coordinates**
- The mesh and datum planes are in *file* coordinates; picks arrive in world coordinates
  (`doc.to_original`). Face indices (selections, region planes' `faces`) are void after a
  mesh edit that changes faces.
- trimesh 5.2: `nondegenerate_faces()` / `unique_faces()` return boolean masks; `split()`
  and `proximity` need networkx / rtree (not installed): use VTK or scipy instead.
- Benchmarks: the editable install's import hook beats `PYTHONPATH`; to time another copy,
  drop the `editable` finder from `sys.meta_path`.
- Installer: its [Run] entry starts the app even after a silent install (that's how an
  update restarts it), so `Start-Process -Wait` on setup waits until the app is closed:
  wait on the setup process only. The update check runs only in a frozen build.
- Packaging: a windowed exe has no stdout (`--self-test` takes a report path); don't `cd`
  into `dist\` in a session that rebuilds.
