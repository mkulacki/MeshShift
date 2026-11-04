# MeshShift

Desktop tool for viewing, aligning and cleaning up triangle meshes (STL scans): reduce the
triangle count without losing geometry, flatten planes and smooth noise while keeping edges.
See [PLAN.md](PLAN.md) for the iteration plan.

## Download (Windows, nothing to install)

From the [GitHub releases](https://github.com/mkulacki/MeshShift/releases):

- `MeshShift-<version>-windows.zip`: extract it anywhere and double-click
  `MeshShift\MeshShift.exe`. Starts fastest.
- `MeshShift-<version>.exe`: a single file, double-click it. It unpacks itself on every start,
  so the first window takes a little longer.

Windows SmartScreen may warn about an unknown publisher (the build isn't code-signed): choose
*More info → Run anyway*. 64-bit Windows 10 or 11.

## Setup from source (Windows)

```powershell
py -3.12 -m venv .venv          # or: path\to\python.exe -m venv .venv
.venv\Scripts\python -m pip install -e ".[dev]"
```

## Run

```powershell
.venv\Scripts\python -m meshshift            # empty window
.venv\Scripts\python -m meshshift part.stl   # open a file directly
```

You can also open files with **File → Open** (Ctrl+O), **File → Open recent**, or by dragging
them onto the window.

### Viewer controls

| Input                          | Action                         |
|--------------------------------|--------------------------------|
| Left drag                      | Rotate                         |
| Middle drag / Shift + left     | Pan                            |
| Wheel / right drag             | Zoom                           |
| F                              | Fit to view                    |
| View cube (top right)          | Click a face, edge or corner to look from there |
| 0 / 1 / 3 / 7                  | Isometric (front-right-top) / front / right / top (Ctrl = opposite side) |
| S / E / W                      | Surface / surface + edges / wireframe |
| B / G / A / P                  | Bounding box / floor grid / orientation axes / parallel projection |
| I                              | Toggle the info panel          |
| O                              | Toggle world origin axes       |
| Ctrl+Z / Ctrl+Y                | Undo / redo (alignment and mesh edits) |
| Ctrl+L                         | Open the Align tab             |
| Ctrl+M                         | Open the Mesh tab              |
| Ctrl+E                         | Export the mesh (aligned, with edits) as STL |
| Ctrl+S / Ctrl+Shift+S          | Save project / save as         |
| F12                            | Save screenshot                |

### Aligning a mesh (Align tab)

1. **Datum planes** → *Region*: click a flat face (click more areas of the same plane to add
   them; raise the tolerance for noisy scans) → *Create*. Or *Points*: click ≥ 3 points.
2. For centring between two faces: *Mid-plane*, click one face, then the opposite one (more
   clicks add areas to the nearer side) → *Create*. Or Ctrl+click two planes in the list →
   *Mid-plane*.
3. **3-2-1 alignment**: plane 1's normal goes to the chosen axis (e.g. bottom → −Z),
   plane 2 fixes the rotation (e.g. side → +X), plane 3 and the checked planes set the
   origin → *Apply alignment*.
4. Quick tools (center, floor, auto, 90° rotations) work at any time; everything is undoable.

Each plane row has buttons to show/hide (eye), rename (pencil, or double-click the name) and
delete it.

### Projects (save work and continue later)

**Ctrl+S** saves a `.meshshift` project: units, alignment and all datum planes (name,
colour, visibility, geometry). Open it again with Ctrl+O, drag & drop or the recent list.
If you edited the mesh (Mesh tab), the edited mesh is saved next to the project as
`<project>_mesh.stl` and the project uses it from then on; your original scan is never
overwritten.

- The project *links* to the STL instead of copying it (scans can be huge). The link is stored
  relative to the project file, so keep them together when moving folders; if the mesh can't
  be found, MeshShift asks you to locate it.
- A fingerprint (SHA-256) of the STL is stored; you get a warning if the mesh changed.
- Unsaved changes are marked with • in the title and you're asked before closing.

STL files carry no units. Pick the file's unit (mm, cm, m, in, ft, µm) from the dropdown in
the **Dimensions** card; the choice is remembered for the next file.

### Editing the mesh (Mesh tab)

Every edit runs in the background with a progress bar and *Cancel*, and is undone with
Ctrl+Z. The Info tab marks an edited mesh *Edited, not saved* until you save a project or
export it (Ctrl+E).

**Reduce triangles** collapses edges where the surface allows it.

- *Target*: the share of triangles to keep (the expected count is shown).
- *Max deviation*: no original vertex ends up farther than this from the reduced surface,
  and no new vertex farther than this from the original. Around the scan's noise keeps
  every real detail; smaller keeps the noise too.
- With both ticked it stops at whichever comes first. Sharp edges and corners are kept, and
  open boundaries (holes, a scan's edge) keep their outline.
- The result shows the measured deviation (max, 99 %, RMS), e.g. an 836k-triangle scan to
  262k with 0.05 mm allowed: max 0.038 mm, in about 25 s.

**Smooth** has two modes:

- *Flatten plane*: *Pick*, then click a flat area (click more areas of the same plane to add
  them; Esc stops picking). A plane is fitted and the area grown to everything within the
  noise of it. *Flatten* projects the area onto the plane; its rim stays where it is, so
  the neighbouring surfaces aren't touched; the selection is then cleared for the next
  plane. *Normal tolerance* (slider or box, 0.1° steps; the selection follows it): raise
  it for noisy scans, lower it to stop at fillets.
- *Smooth area*: removes noise but keeps sharp edges and the volume (no shrinking).
  *Area* is the whole mesh or a *Brush*: *Pick* and click; each click selects the connected
  surface within the brush radius. *Strength* is how many filtering passes run (more
  removes coarser noise). Faces meeting at more than *Keep edges sharper than* are never
  averaged, so the edge between them stays sharp. Only vertices inside the selection move;
  its rim and open boundaries stay.

## Tests

```powershell
.venv\Scripts\python -m pytest              # about 3 s, in parallel
.venv\Scripts\python -m pytest --run-slow   # plus the tests on real scans (scans\ folder)
```

## Build the Windows executable

```powershell
.venv\Scripts\python -m pip install -e ".[dev,build]"
.venv\Scripts\python packaging\build.py --onefile
```

This writes `dist\MeshShift-<version>-windows.zip` and `dist\MeshShift-<version>.exe`
(PyInstaller, spec in `packaging\MeshShift.spec`). Each build is checked with
`MeshShift.exe --self-test`, which opens the window off screen and reduces and smooths a
small mesh in a child process, like the Mesh tab does.

## License

MIT, see [LICENSE](LICENSE).
