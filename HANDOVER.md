# MeshShift: handover

State of the project and how to pick it up on any machine. Last updated 2026-12-11. Last private release **0.3.1** (still with the CAD tab). Since then, on `main`: the
CAD and Model tabs were removed (kept on branch `model-tab-f5`), the Mesh tab and a view
cube were added; then the in-app update (check GitHub, download, run the installer).

- [PLAN.md](PLAN.md): iterations, what's built with numbers, what could come next.
- [README.md](README.md): user guide.
- [CLAUDE.md](CLAUDE.md): rules, code map, technical gotchas (for coding agents and people).

## 1. Where things are

| What | Where |
| --- | --- |
| Code | `https://github.com/mkulacki/MeshShift`, branch `main` |
| Mesh → CAD work (CAD tab, Model tab F1–F5) | branch `model-tab-f5`, local only (with the history before 2026-11-04, in the owner's backup bundle) |
| Releases | none on GitHub yet: history restarted 2026-11-04 when the repo went public (MIT); the next release is the first public one |
| Benchmark scans | `scans/` (not committed, ask the owner): a housing (23k triangles), a casting (500k, partial), a pistol (836k) |

## 2. Set up on a new device (Windows)

```powershell
git clone https://github.com/mkulacki/MeshShift.git
cd MeshShift
py -3.12 -m venv .venv
.venv\Scripts\python -m pip install -e ".[dev]"
.venv\Scripts\python -m pytest              # 66 tests, ~3 s
.venv\Scripts\python -m meshshift           # the app
.venv\Scripts\python tools\smoke_mesh.py    # Mesh tab smoke run, screenshots in tools\shots\
```

Windows release: `pip install -e ".[dev,build]"`, Inno Setup 6 (`winget install
JRSoftware.InnoSetup`), then `packaging\build.py --installer` (zip + `-setup.exe` +
`.sha256`, checked with `MeshShift.exe --self-test`; ~5 min; setup ~124 MB). Publishing and
the in-app update: README → *Publishing a release*. An existing venv may still have
`cadquery-ocp` installed; it's unused (`pip uninstall cadquery-ocp`).

## 3. What is done

- **Viewer and aligner** (Iterations 1–2): loading, views (clickable view cube, 26
  directions, animated), units, datum planes, 3-2-1, undo/redo, projects.
- **Mesh tab** (Iteration 5): reduce triangles with a target and / or a max deviation
  (bound verified both ways), flatten a picked plane, feature-preserving smoothing of the
  whole mesh or brushed areas. Edits are undoable and saved next to the project.

Verification: 66 tests pass; `tools/smoke_mesh.py` passes on a generated noisy box, the
housing and the pistol (reduce, undo/redo, flatten, smooth, brush, save + reopen);
`tools/smoke_view.py` checks the view cube and the view shortcuts; `tools/smoke_align.py`
the mid-plane; `tools/smoke_update.py` the update flow. Smoke scripts keep their settings
under the organisation `MeshShift-smoke`, apart from the user's.

## 4. What is next

Ask the owner; proposals in PLAN.md → Iteration 5 → *Next* (speed of Reduce on big scans,
a looser internal bound, smoothing preview, hole filling, debris removal). Also: a new
release (0.4.0?) once the owner is happy with the Mesh tab.

## 5. Open items and decisions

- Decided 2026-11-02: focus on aligning and mesh tools; mesh → CAD parked on
  `model-tab-f5` (local only, not on GitHub).
- Working agreements: commit only when the owner asks; unit tests plus a real-app smoke
  test with screenshots before reporting a feature done.
- Code signing: open. Smart App Control blocks unsigned apps with no override, and on this
  dev machine it now and then blocks VTK DLLs in the venv on first load (smoke runs crash
  with "DLL load failed"; a rerun passes). Signing the exe and installer needs a
  certificate: the owner's call.
- Smoke scripts need an unlocked screen: on the lock screen VTK can't start OpenGL
  ("Failed to initialize OpenGL functions", then a crash).
