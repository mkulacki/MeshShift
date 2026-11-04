# MeshShift: development plan

Desktop app for viewing, aligning and editing triangle meshes (STL scans). Python 3.12,
PySide6, PyVista/VTK, trimesh + NumPy/SciPy, pytest. `core/` is pure logic (no Qt), `ui/`
the thin Qt layer. Code map and gotchas: [CLAUDE.md](CLAUDE.md). State and setup:
[HANDOVER.md](HANDOVER.md).

**Current direction (owner, 2026-11-02): aligning, plus mesh tools: reduce triangles
without losing geometry, flatten / smooth while keeping the shape (Iteration 5).**

## Iterations 1–2: viewer and aligner ✅

- Viewer: STL loading in the background, display modes, standard views, info panel, file
  units (mm, cm, m, in, ft, µm), recent files, screenshots, dark card-based UI.
- Aligner: alignment is one 4×4 transform on `MeshDocument` with undo/redo (the mesh
  itself only changes through Mesh tab edits). Quick tools (centre, floor, PCA,
  rotations), datum planes (points, region, mid-plane), 3-2-1 alignment, aligned STL
  export, `.meshshift` projects (mesh link + SHA-256 check, unit, transform, features).
- Later, if wanted: OBJ/PLY/3MF, multiple bodies, ICP to a reference, rotate gizmo.

## Iterations 3–4: mesh → CAD (parked on branch `model-tab-f5`)

Iteration 3 (CAD tab: region / primitive conversion to STEP, OpenCASCADE) and Iteration 4
(Model tab: feature-based reverse engineering, F1–F4 plus F5 work in progress) were removed
from `main` on 2026-11-02 at the owner's request, to focus on aligning and mesh tools.
Everything (code, tests, smoke scripts, plans, gotchas) is on branch `model-tab-f5`; its
PLAN.md has the details and the F5 plan. `cadquery-ocp` is no longer a dependency.

## Iteration 5: mesh tools (Mesh tab) — built 2026-11-02

Edits replace the document's mesh (undoable; saved next to the project on save).

- **Reduce triangles** (`core/mesh/decimate.py`): quadric edge collapse, vectorised in
  passes; target share and / or max deviation, whichever stops first. The deviation bound
  holds both ways: new vertices by the quadric (unit planes), original vertices by checking
  each against the new triangles on every collapse. Sharp edges kept by the quadrics, open
  boundaries by boundary planes. Measured afterwards (VTK distance) and shown.
  Numbers: pistol 836k → 262k at 0.05 mm (max 0.038, ~25 s), → 480k at 0.02 (max 0.020,
  ~21 s), → 84k at 10 % without a limit (max 0.13, ~23 s); housing 23.7k → 14k at 0.05.
  Flat areas collapse to a few triangles (a subdivided box → its 12 faces' worth).
- **Flatten plane**: click flat areas; grown by normals, then by distance to the fitted
  plane (fills noise holes; dropped if the fit gets worse), projected onto the plane; the
  rim stays.
- **Smooth area**: bilateral normal filtering + vertex update (Sun et al.): no shrinking,
  edges sharper than a set angle stay sharp; whole mesh or brushed areas (radius,
  connected). Pistol whole mesh in ~4 s.

### Next (proposed, ask the owner)

- Speed: reduce at 800k takes 20–30 s (NumPy passes); a compiled kernel or fewer passes
  would help if it matters.
- The deviation limit is conservative (measured max ≈ 0.4–0.8 × the limit): a retry with
  a looser internal bound could reduce further.
- Smoothing: a preview / deviation colour map before applying; per-feature strength.
- Hole filling, removing small disconnected pieces (scan debris), OBJ/PLY export.

## Testing

Every core feature gets unit tests on synthetic meshes with known answers (`tests/`),
plus a scripted real-app smoke test with screenshots
(`tools/smoke_*.py`, output in `tools/shots/`), on the benchmark scans where relevant.
