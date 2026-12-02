# MF6-MVP-09 — native DISV polygon postprocessor (local candidate)

Base: published source archive `9dbe192` plus the original overlays MVP-01 through MVP-08 in order. Expected user checkout: `5d27a0b`. No version bump, publication, tag, or binary distribution. Existing structured-grid geometry, import, rendering, and data contracts remain in place. The native DISV path is separate, so existing DIS/PMWIN functions do not receive fabricated row/column coordinates.

## Install and single-run acceptance

From the repository root with MVP-08 already applied:

```bash
unzip -o PumpViewer_MF6-MVP-09.zip -d .
python -m pip install -e '.[test]' --no-deps
python -m pip check
export PV_MF6_EXE="$(command -v mf6)"
git diff --check
bash scripts/run_mvp09_checks.sh
```

Keep Python 3.13.5, FloPy 3.12.0, MF6 6.8.2, PySide6 6.12.0, PyVista 0.49.2, VTK 9.7.2, NumPy 2.5.5 and the existing Matplotlib installation. No new dependencies. The shell script writes all logs and outputs under its printed temporary evidence directory. It performs real solver runs, all PNG/JSON/CSV exports, analytical numerical assertions, new tests and the entire pytest suite. Default 3D rendering is mandatory; on Linux without a working VTK offscreen renderer, `PV_DISV_SKIP_3D=1 bash scripts/run_mvp09_checks.sh` runs the other checks and explicitly leaves graphical acceptance incomplete.

## CLI examples

Set `D` to the `models` subdirectory of the evidence directory printed by the script:

```bash
A="$D/a/mfsim.nam"
B="$D/b/mfsim.nam"
R="$D/refined/mfsim.nam"

pump-viewer disv --modflow "$A" --totim 1 --layer 1 --probe 10 .5 --export-map head.png
pump-viewer disv --modflow "$A" --kind concentration --component solute --totim 1 --export-map concentration.png
pump-viewer disv --modflow "$B" --kind drawdown --baseline "$A" --totim 1 --export-map drawdown.png
pump-viewer disv --modflow "$R" --totim 1 --layer 2 --section-line 100 201.5 104 201.5 --export-section refined-section.png --export-3d refined-3d.png
pump-viewer compare --disv --a "$A" --b "$B" --kind head --totim 1 --export-map delta.png
pump-viewer calibrate --disv --modflow "$A" --observations "$D/a/measurements.csv" --totim 1 --export calibration
pump-viewer zonebudget --disv --modflow "$A" --zones "$D/a/zones.csv" --totim 1 --export zonebudget
```

`--baseline` is a *calculated DISV reference project*, not the structured NPZ baseline. If the reference has multiple saved states, specify `--baseline-time`; for drawdown comparison supply `--baseline-a` and `--baseline-b`, with one common explicit baseline time if both are transient. Difference convention is B minus A. Concentration comparison requires matching component name and the user must verify species and mass/volume units. `--grb` can override the default binary grid path for the primary project. Alternate scenarios/reference projects use their default GRB paths.

In an interactive graphical session:

```bash
unset QT_QPA_PLATFORM
pump-viewer disv --modflow "$R" --totim 1 --layer 2 --gui
pump-viewer disv --modflow "$A" --kind concentration --totim 1 --gui
pump-viewer compare --disv --a "$A" --b "$B" --kind head --totim 1 --gui
pump-viewer calibrate --disv --modflow "$A" --observations "$D/a/measurements.csv" --totim 1 --gui
pump-viewer zonebudget --disv --modflow "$A" --zones "$D/a/zones.npy" --totim 1 --gui
```

Alternatively, click **Open MF6 DISV** in the regular desktop toolbar. Choose map, line section, interactive 3D, calibration map/scatter/series or zone chart/table. The 3D view is an independent VTK plotter that closes before returning to the dialog; it is not embedded in the legacy VTK controller. CLI exports are the supported file export route. Change saved TOTIM manually and refresh; automatic DISV animation and point time series are not implemented. GUI opens one calculated project at a time; it does not modify solver files. For an already rebuilt macOS application replace `pump-viewer` with `"$APP/Contents/MacOS/PumpViewer"`.

## Data contracts and assumptions

- DISV is native `(NLAY, NCPL)`; no synthetic rectangular geometry. The binary HDS/UCN storage shape `(NLAY, 1, NCPL)` is internal only. Indexing exposed to users is **one-based** `layer,cell2d`.
- DISV input geometry and GRB geometry, ordering, origin, rotation, elevations and IDOMAIN must agree. World/model X/Y include model offsets and rotation. No CRS transformation. The same geometry but stale output/GRB cannot be excluded purely by geometry; use files from the same run.
- Only convex nondegenerate polygons are supported (collinear edge vertices allowed); concave/self-intersecting polygons fail explicitly. The section intersects each cell polygon with the line and displays cell-constant values; no interpolation. A probe on a shared edge or a line overlapping an internal edge is rejected rather than selecting arbitrarily. 3D is a native PyVista UnstructuredGrid of triangular wedges, each wedge retaining its original node ID. Values are cell scalars, not a water-table surface.
- Exactly one GWF, optionally one matching GWT. Explicit metres and known TDIS units; saved times only; no ATS or advanced water-budget packages. Inactive and pass-through cells and binary sentinel values are masked. No DISU, mass budget, particle tracking, resampling, automatic animation, or large-model performance claim.
- Zone arrays: nonnegative integer `.npy` shape `(NLAY, NCPL)` or complete CSV `layer,cell2d,zone`. Inactive cells require zone 0. FLOW-JA-FACE uses GRB IA/JA; diagonal ignored, reciprocal rates checked. Saved rates, not accumulated volumes. Only supported water-budget terms; no reconstruction of gross constant-head flux or proof of budget completeness. See MVP-08.
- Calibration CSV: `id,layer,cell2d,totim,observed`; optional `--obs-output` MF6 OBS (simulated, independently verified against saved HEAD). Residual = calculated minus observed. NRMSE = 100 * RMSE / paired observed range; null if range zero. No temporal interpolation; invalid cells and unsaved times explicitly excluded. Statistics are unweighted per valid cell/pair.

## Analytical checks

Scenario A: four unequal-width cells (5/10/10/15 m), cross-section 10 m², centers 2.5/10/20/32.5 m, K=1 m/day, fixed heads 8 and 5 m. Expected heads [8, 7.25, 6.25, 5] m, mean 6.625 m and 1 m³/day transfer from zone 1 to 2. Concentration constant 7 in matching GWT.

Scenario B: left fixed head 11 m, right 5 m; expected heads [11, 9.5, 7.5, 5] m, 2 m³/day, GWT concentration constant 14. Delta head B−A [3, 2.25, 1.25, 0], mean 1.625, RMS sqrt(3.90625); delta drawdown relative to A = negative delta head; delta concentration 7 everywhere.

Refined model: coarse pentagonal cell with two smaller neighbors, two layers, one inactive cell, world origin (100,200), five valid heads of 7 m. Calibration measurements use independent analytical heads plus ±0.1/0.3 m errors: four pairs, ME 0, MAE 0.2, RMSE sqrt(0.05), no exclusions. These are expected values, not yet measured solver outputs in the development environment.

Full automatic export count: 14 PNG, 12 JSON, 7 CSV. With explicit 3D-render skip: 13 PNG, 11 JSON, 7 CSV. Target new core tests: 23 passed; new Qt GUI test: 1 passed; full suite target: 607 passed / 23 skipped / 0 failed, assuming the same user environment and optional fixtures. Local verification without FloPy, VTK/PyVista, MF6 or Qt: 17 passed / 6 skipped in new core tests; selected existing and new io suites: 143 passed / 36 skipped. Real solver and native GUI/3D remain to be accepted.
