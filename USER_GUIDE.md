# Pump Viewer 1.0.0 — User Guide

## 1. Starting the viewer

The viewer opens one model per window. Start it with the model on the command line (macOS: inside
the app bundle `PumpViewer.app/Contents/MacOS/PumpViewer`):

```bash
pump-viewer --pmwin /path/to/project
pump-viewer --modflow /path/to/mfsim.nam
# Explicit external head reference (same grid and units)
pump-viewer --pmwin /path/to/project --baseline /path/to/reference.npz --mode drawdown
```

Optional start state: `--mode head|drawdown`, `--layer N` (1-based), `--totim T` (exact saved time),
`--ve V`. When PMWIN is opened normally in the GUI, the first saved head state is the
initial relative reference, not natural background. Other structured models may
open with heads only until a reference is selected. Explicit CLI drawdown requires
`--baseline`.

### Drawdown reference (structured PMWIN / MODFLOW DIS)

In an open flow window choose **Analysis → Drawdown reference…**. Select one of:

- First saved state (relative change only).
- Starting heads (STRT from BAS/BAS6 or IC, only by explicit selection).
- A saved state in a declared steady stress period, if available. The file's
  steady declaration is not proof of natural conditions. For the verified mm4
  project the conflicting SS flag is not offered as a steady reference.
- Any exact saved TOTIM (the frame index, period and step are shown).
- An external NPZ `natural_heads` or single-state HEAD file. The user must verify
  correspondence of the external grid and physical interpretation.

The map, 3D view and colour bars identify the selected reference. Positive Δh
means reference head minus current head; switching the reference does not change
the stored heads or the model files. The selection is session-local. A new fixed
scale is calculated in the background. DISV retains its separate reference
workflow. CLI tokens for structured grids: `@first-saved`, `@strt`,
`@saved:INDEX:TOTIM`, `@steady:INDEX:TOTIM` (zero-based INDEX, exact TOTIM).

*Help → About Pump Viewer* shows the version, commit and platform.

## 2. Window layout

| Area | Purpose |
| --- | --- |
| Toolbar | data mode (head / drawdown), layer, time, colour scale, contour step, VE, ¼ cut, Fit map / Fit 3D, ⤢ Map / ⤢ 3D (maximise one view), ▾ Panels (collapse docks) |
| Map (left view) | selected layer, contours, drains / HFB, observation points; click a cell to select it |
| 3D block (right view) | all or selected layers, vertical exaggeration, ¼ cut-away, pathlines and particles |
| Colour bar band | under the views, in its own band — zooming never moves data under the legend |
| *Model / layers* dock | model tree, data sources, QC status, experimental results |
| *3D layers* dock | per-layer visibility and opacity, geometry/field colouring, depth peeling (if supported) |
| *Selected cell* dock | head, Δh, layer top/bottom, QC flags of the clicked cell; *Plot time series* |
| Bottom tabs | *Vertical section*, *Water budget*, *Observations*, *Animation* |

The window works from 1280×720 upward; docks scroll when space is short. *View* menu re-opens closed docks.

## 3. Time and playback

The timeline steps through **saved** time steps only (TOTIM shown exactly as stored). Buttons: previous,
play/pause, stop (back to the first step), next; speed and *Loop*. Playback never interpolates between steps.

## 4. Colour scales

Head and drawdown use a per-layer scale over all saved times by default (stable colours during
playback); global (all layers) and manual (`vmin`/`vmax`) are available. The scale scope is written
into the colour-bar title and every export JSON.

## 5. Vertical section

Choose a row, a column or *Select two points* on the map. Options: *Fill*, *Contour labels*,
*Cell boundaries*, *DRN/HFB*. *Fit section* resizes the bottom panel so the whole section is visible.
The section scale (robust / global / manual) is independent of the map scale.

## 6. Water budget

Rate, cumulative or period budget from the CBC file for the whole model, a layer or a zone file;
chart or table view; export PNG / CSV. Inflow, outflow and the discrepancy (%) are shown.

## 7. Observations

PMWIN observation points are listed with coordinates; when model results exist, modelled series at
those points can be plotted and exported (*Export CSV*, *Export PNG*). *Show observations* toggles
the markers on the map.

## 8. Pathlines and particles

*Show pathlines* computes frozen-field streamlines for the chosen seed layers (drains, a grid or a
clicked cell), forward / backward / both, using the current saved step as the flow field. The
porosity source (project file, text file, user override or the assumed default 0.25) is shown in
the legend. *Natural project…* adds the natural scenario for comparison. *Particle PNG* exports the map.

## 9. Animation tab

- **Particles:** Play / Pause / Stop, count (≤ 500), style (Scientific or Presentation), *Reference
  lines*, *Loop particles*. Particles move along pathlines of a frozen reference time; they are an
  illustration of the flow field, not a transient transport simulation.
- **Camera:** orbit angle, elevation, direction and duration; *Set current view as start/end*, *Reset camera*.
- **Play all** runs model time, particles and the camera together.
- **Export animation…** opens the export dialog: view (map / 3D / combined), MP4 / GIF / PNG
  sequence, 720p / 1080p, 15 / 24 / 30 fps, duration, final hold. The export runs in a separate
  process, the window stays usable, *Cancel* stops it, removes partial output and leaves a previous
  file with the same name untouched.

## 10. Experimental results

If the project contains MT3DMS UCN files or IBS/SUB/SWT deformation output, the model tree lists
them; opening one shows a linked window marked **EXPERIMENTAL** (verified on synthetic files only).

## 11. Exports

Map / 3D / section / budget PNG and CSV exports are available from the corresponding panels and from
the command line. Every export writes `<file>.json` with version, commit, source files, time, layer,
scale and QC notes.
