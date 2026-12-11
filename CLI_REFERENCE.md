# Pump Viewer 0.10.0 beta — CLI Reference

`pump-viewer` (frozen builds: `PumpViewer` / `PumpViewer.exe`) either opens the GUI on a model or,
when an `--export-*` / `--list-*` option is given, runs headless and exits.

Exit codes: `0` success · `2` invalid arguments or failed export (message on stderr) · `3` offscreen
rendering unavailable (animation export) · `4` animation export cancelled (partial output removed,
previous file kept).

## Examples

```bash
pump-viewer --version
# GUI
pump-viewer --pmwin PROJECT --baseline natural.npz --mode drawdown --layer 1 --totim 180
# 2D / 3D / section PNG (+ .json)
pump-viewer --pmwin PROJECT --baseline natural.npz --mode drawdown --layer 1 --totim 180 --export-map map.png
pump-viewer --pmwin PROJECT --baseline natural.npz --mode drawdown --totim 180 --ve 20 --export-3d block.png
pump-viewer --pmwin PROJECT --baseline natural.npz --mode drawdown --totim 180 --section-row 105 --export-section row105.png
# water budget
pump-viewer --pmwin PROJECT --export-budget-csv budget.csv --budget-quantity rate
# cell time series
pump-viewer --pmwin PROJECT --baseline natural.npz --mode drawdown --cell 1 94 109 --export-timeseries cell.csv
# pathlines (backward from drains of layers 1 and 3, porosity override 0.30)
pump-viewer --pmwin PROJECT --totim 180 --particle-layers 1 3 --particle-seeds drains \
            --particle-direction backward --particle-porosity 0.30 --export-particles paths.png
# animations
pump-viewer --pmwin PROJECT --baseline natural.npz --layer 1 --export-animation dd.mp4 \
            --animation-view map --animation-model-time --animation-duration 15 --animation-fps 24 \
            --animation-resolution 1080p --animation-preset presentation
pump-viewer --pmwin PROJECT --baseline natural.npz --layer 1 --export-animation combined.mp4 \
            --animation-view combined --animation-model-time --animation-duration 30 --animation-camera \
            --animation-particles --animation-reference-totim 180 --animation-particle-layers 1 3 \
            --animation-color-mode geometry --animation-block-opacity 0.35 --animation-preset presentation
pump-viewer ... --export-animation preview.gif --animation-resolution 720p --animation-fps 15
pump-viewer ... --export-animation frames_dir --animation-format png
pump-viewer ... --export-animation dd.mp4 --animation-preview         # start/middle/end PNG only
pump-viewer ... --export-animation dd.mp4 --animation-cancel-file stop.flag   # cancel by creating stop.flag
# experimental results
pump-viewer --pmwin PROJECT --list-transport-components
# MF6 GWT: open linked concentration window at saved transport TOTIM
pump-viewer --modflow PLUME/mfsim.nam --mode concentration --component solute --totim 100
# MF6 GWT: PNG + JSON per view, same saved transport TOTIM
pump-viewer --modflow PLUME/mfsim.nam --data concentration --component solute --totim 50 \
            --export-map c-map.png --export-3d c-block.png --section-row 6 --export-section c-section.png
pump-viewer --pmwin PROJECT --list-deformation-results
```

Notes:
- Layers, rows, columns, steps and periods are **1-based** (MODFLOW convention).
- `--totim`, `--animation-start/end/reference-totim` must match a saved TOTIM exactly.
- `--ve` on the command line accepts 0.1–30; the GUI spin box allows up to 100.
- MP4 requires FFmpeg (`PATH` or `--ffmpeg-path`). Without it, MP4 export fails with a clear message; GIF/PNG work.
- A cancelled or failed animation export leaves no video/frames, only a status sidecar
  `<output>.json` with `"result": "cancelled"|"failed"` (or `<output>.failed.json` when an earlier
  successful export with that name exists, which stays untouched).
- `--gui-smoke` is a platform self-test used by the release pipeline.

## Full option list (verbatim `pump-viewer --help`, version 0.10.0 beta)

```text
usage: pump-viewer [-h] [--version] [--pmwin PMWIN] [--modflow MODFLOW]
                   [--baseline BASELINE] [--export-map PNG] [--export-3d PNG]
                   [--export-section PNG] [--export-particles PNG]
                   [--particle-layers PARTICLE_LAYERS [PARTICLE_LAYERS ...]]
                   [--particle-direction {forward,backward,both}]
                   [--particle-seeds {drains,grid,click}]
                   [--particle-cell L R C]
                   [--particle-porosity PARTICLE_POROSITY]
                   [--particle-porosity-file TXT]
                   [--particle-scenario {pumping,natural,both}]
                   [--particle-natural PROJECT] [--export-budget PNG]
                   [--export-budget-csv CSV] [--budget-view {chart,table}]
                   [--budget-quantity {rate,cumulative,period}]
                   [--budget-layer BUDGET_LAYER | --budget-zone BUDGET_ZONE]
                   [--budget-zones FILE] [--budget-step BUDGET_STEP]
                   [--budget-period BUDGET_PERIOD]
                   [--section-row SECTION_ROW |
                   --section-column SECTION_COLUMN |
                   --section-segment X1 Y1 X2 Y2]
                   [--section-scale {robust,global,legacy,manual}]
                   [--section-percentile SECTION_PERCENTILE]
                   [--section-layers SECTION_LAYERS [SECTION_LAYERS ...]]
                   [--section-stats] [--section-cell-grid] [--ve VE]
                   [--layer LAYER] [--mode {head,drawdown,concentration}] [--totim TOTIM]
                   [--contour-step CONTOUR_STEP]
                   [--scale {layer,global,manual}] [--block-scale {map,full}]
                   [--block-scope {all,selected}] [--vmin VMIN] [--vmax VMAX]
                   [--robust-pctl ROBUST_PCTL]
                   [--export-timeout EXPORT_TIMEOUT] [--list-observations]
                   [--export-observations CSV] [--observation-id ID]
                   [--cell LAYER ROW COLUMN] [--export-timeseries CSV]
                   [--export-timeseries-png PNG] [--list-transport-components]
                   [--data {head,drawdown,concentration,compaction,subsidence}]
                   [--component ID] [--list-deformation-results]
                   [--units {m,mm}] [--export-animation FILE]
                   [--animation-view {map,3d,combined}]
                   [--animation-format {mp4,gif,png}]
                   [--animation-duration ANIMATION_DURATION]
                   [--animation-fps {15,24,30}]
                   [--animation-resolution ANIMATION_RESOLUTION]
                   [--animation-start ANIMATION_START]
                   [--animation-end ANIMATION_END] [--animation-model-time]
                   [--animation-camera]
                   [--animation-orbit-angle ANIMATION_ORBIT_ANGLE]
                   [--animation-orbit-duration ANIMATION_ORBIT_DURATION]
                   [--animation-orbit-elevation ANIMATION_ORBIT_ELEVATION]
                   [--animation-counter-clockwise] [--animation-particles]
                   [--animation-particle-count ANIMATION_PARTICLE_COUNT]
                   [--animation-particle-mode {illustrative,estimated}]
                   [--animation-reference-totim ANIMATION_REFERENCE_TOTIM]
                   [--animation-particle-layers ANIMATION_PARTICLE_LAYERS [ANIMATION_PARTICLE_LAYERS ...]]
                   [--animation-block-opacity ANIMATION_BLOCK_OPACITY]
                   [--animation-all-layers {yes,no}]
                   [--animation-cutaway {on,off}]
                   [--animation-preset {presentation,none}]
                   [--animation-spec JSON] [--animation-progress]
                   [--animation-cancel-file PATH] [--ffmpeg-path EXE]
                   [--animation-style {scientific,presentation}]
                   [--animation-max-pathlines ANIMATION_MAX_PATHLINES]
                   [--animation-display-layers ANIMATION_DISPLAY_LAYERS [ANIMATION_DISPLAY_LAYERS ...]]
                   [--animation-no-pathlines]
                   [--animation-color-mode {field,geometry}]
                   [--animation-layer-opacity ANIMATION_LAYER_OPACITY [ANIMATION_LAYER_OPACITY ...]]
                   [--animation-hide-layers ANIMATION_HIDE_LAYERS [ANIMATION_HIDE_LAYERS ...]]
                   [--animation-final-hold {0.0,1.0,2.0}]
                   [--animation-preview] [--gui-smoke JSON]

options:
  -h, --help            show this help message and exit
  --version             show program's version number and exit
  --pmwin PMWIN         PMWIN project directory
  --modflow MODFLOW     MF2005/NWT or MF6 GWF/DIS: .nam, mfsim.nam or directory
  --baseline BASELINE   NPZ natural_heads or one-frame binary HEAD
  --export-map PNG      Batch-export 2D PNG and PNG.json
  --export-3d PNG       Batch-export 3D PNG and PNG.json
  --export-section PNG  Export vertical section of all layers and PNG.json
  --export-particles PNG
                        Instantaneous pathlines and PNG.json (map)
  --particle-layers PARTICLE_LAYERS [PARTICLE_LAYERS ...]
                        Seed layers (1-based); defaults to --layer
  --particle-direction {forward,backward,both}
  --particle-seeds {drains,grid,click}
  --particle-cell L R C
  --particle-porosity PARTICLE_POROSITY
                        User override: uniform effective porosity
  --particle-porosity-file TXT
                        User override: spatial effective porosity (PMWIN ASCII
                        matrices per layer)
  --particle-scenario {pumping,natural,both}
  --particle-natural PROJECT
                        Explicit natural project with heads and CBC
  --export-budget PNG   Export water budget and PNG.json
  --export-budget-csv CSV
                        Export budget table and CSV.json
  --budget-view {chart,table}
  --budget-quantity {rate,cumulative,period}
  --budget-layer BUDGET_LAYER
  --budget-zone BUDGET_ZONE
  --budget-zones FILE
  --budget-step BUDGET_STEP
                        Step number (1-based)
  --budget-period BUDGET_PERIOD
                        Period number (1-based) for --budget-step
  --section-row SECTION_ROW
                        Section row, MODFLOW (1-based)
  --section-column, --section-col SECTION_COLUMN
                        Section column, MODFLOW (1-based)
  --section-segment, --section-points X1 Y1 X2 Y2
                        Two points in local model coordinates
  --section-scale {robust,global,legacy,manual}
                        Section drawdown scale (default robust; legacy =
                        former D scale)
  --section-percentile SECTION_PERCENTILE
                        Central percentile for robust section scale
  --section-layers SECTION_LAYERS [SECTION_LAYERS ...]
                        Target layers for robust scale (1-based)
  --section-stats       JSON diagnostics for selected section; no Qt without
                        PNG
  --section-cell-grid   Draw vertical section cell boundaries
  --ve VE               Vertical exaggeration (0.1..30; default 20)
  --layer LAYER         MODFLOW layer number, 1-based (default: 1)
  --mode {head,drawdown,concentration}
                        Data mode for the viewer or exports (default: head)
  --totim TOTIM         Exact saved TOTIM for the viewer or exports (default:
                        first saved frame)
  --contour-step CONTOUR_STEP
                        Contour interval, model head units (default: 1 for
                        head, 0.5 for drawdown)
  --scale {layer,global,manual}
                        Drawdown scale scope for exports (default: layer)
  --block-scale {map,full}
                        3D colour range: match selected map layer or use full
                        all-layer range
  --block-scope {all,selected}
                        3D geometry: all layers or selected layer only
                        (default: all)
  --vmin VMIN           Manual color scale minimum (with --scale manual)
  --vmax VMAX           Manual color scale maximum (with --scale manual)
  --robust-pctl ROBUST_PCTL
                        Robust central percentile for drawdown scales, e.g.
                        99.5 (default: 100)
  --export-timeout EXPORT_TIMEOUT
                        Maximum seconds for batch render and scans
  --gui-smoke JSON      Platform smoke test: open the main window with the
                        model, screenshot, run and cancel one background
                        export, close; report to JSON (exit 0 = all passed)

observations and cell time series:
  --list-observations   List PMWIN observation files and points
  --export-observations CSV
                        Export observation points (1-based indices)
  --observation-id ID   Observation point id (e.g. head:12) or head point name
  --cell LAYER ROW COLUMN
                        Cell, 1-based
  --export-timeseries CSV
                        Head/Δh (--mode) of the cell over all stored steps
  --export-timeseries-png PNG
                        Time-series plot PNG (headless)

MT3DMS / MF6 GWT transport (read-only):
  --list-transport-components
                        Inventory of MT3DMS or MF6 GWT concentrations
  --data {head,drawdown,concentration,compaction,subsidence}
                        Quantity for viewer and exports (concentration =
                        MT3DMS or MF6 GWT; compaction / subsidence = MODFLOW
                        IBS/SUB/SWT output)
  --component ID        Transport component id (e.g. MT3D001 or solute)

Compaction / subsidence (read-only, V1 stage 5):
  --list-deformation-results
                        List IBS/SUB/SWT packages, deformation outputs and
                        observation files
  --units {m,mm}        Display/export units of compaction / subsidence
                        (source arrays unchanged)

animation export (V1 stage 8, headless, no GUI):
  --export-animation FILE
                        MP4 / GIF file or PNG-sequence directory
  --animation-view {map,3d,combined}
  --animation-format {mp4,gif,png}
                        Default: from the file extension
  --animation-duration ANIMATION_DURATION
                        Seconds of video
  --animation-fps {15,24,30}
  --animation-resolution ANIMATION_RESOLUTION
                        1280x720 / 1920x1080 (or 720p / 1080p)
  --animation-start ANIMATION_START
                        First saved TOTIM (default: first)
  --animation-end ANIMATION_END
                        Last saved TOTIM (default: last)
  --animation-model-time
                        Animate saved model time steps
  --animation-camera    Camera orbit
  --animation-orbit-angle ANIMATION_ORBIT_ANGLE
                        Degrees (default 60)
  --animation-orbit-duration ANIMATION_ORBIT_DURATION
                        Seconds (default: whole video)
  --animation-orbit-elevation ANIMATION_ORBIT_ELEVATION
  --animation-counter-clockwise
  --animation-particles
                        Animated particles (frozen reference field)
  --animation-particle-count ANIMATION_PARTICLE_COUNT
  --animation-particle-mode {illustrative,estimated}
  --animation-reference-totim ANIMATION_REFERENCE_TOTIM
                        Frozen reference flow field (saved TOTIM)
  --animation-particle-layers ANIMATION_PARTICLE_LAYERS [ANIMATION_PARTICLE_LAYERS ...]
                        Seed layers, 1-based (default --layer)
  --animation-block-opacity ANIMATION_BLOCK_OPACITY
  --animation-all-layers {yes,no}
  --animation-cutaway {on,off}
  --animation-preset {presentation,none}
  --animation-spec JSON
                        Frozen ExportSpec written by the GUI
  --animation-progress  JSON progress lines on stdout
  --animation-cancel-file PATH
                        cancel the export as soon as this file exists
                        (portable alternative to SIGINT/SIGTERM/CTRL_BREAK;
                        exit code 4, partial output removed, previous file
                        kept)
  --ffmpeg-path EXE     Explicit FFmpeg executable

animation style (V1 stage 9.4/9.5, shared with the GUI):
  --animation-style {scientific,presentation}
                        Default: from --animation-preset
  --animation-max-pathlines ANIMATION_MAX_PATHLINES
                        Displayed reference lines (all calculated are kept)
  --animation-display-layers ANIMATION_DISPLAY_LAYERS [ANIMATION_DISPLAY_LAYERS ...]
                        Seed layers drawn, 1-based (default all)
  --animation-no-pathlines
                        Hide reference lines; particles keep moving
  --animation-color-mode {field,geometry}
                        3D colours: quantitative field / layer geometry
  --animation-layer-opacity ANIMATION_LAYER_OPACITY [ANIMATION_LAYER_OPACITY ...]
                        Opacity per model layer L1..Ln
  --animation-hide-layers ANIMATION_HIDE_LAYERS [ANIMATION_HIDE_LAYERS ...]
                        Model layers hidden in 3D, 1-based
  --animation-final-hold {0.0,1.0,2.0}
                        Seconds holding the last step
  --animation-preview   Only write start / middle / end control frames (PNG)
```

## MVP-12 GIS and paired reader benchmark

`pump-viewer contours --help`, `pump-viewer gis-export --help`, `pump-viewer benchmark --help`. Examples and CRS conventions in [MVP-12](MF6_MVP_12.md).

### Engineering PDF report

`pump-viewer report --modflow MODEL/mfsim.nam --totim TIME --output report.pdf`
(or `--pmwin PROJECT`; add `--disv` for vertex grids). Options include
`--baseline`, `--baseline-time` (DISV), `--zones`, `--observations`,
`--obs-output`, `--site`, `--layer`, `--step`, `--section-row`,
`--section-line X1 Y1 X2 Y2` (DISV), `--georef`, `--crs`, `--overlay`,
`--overlay-native`. Use `--gui` instead of `--output` for the report dialog.
Missing optional inputs are documented; explicit invalid inputs fail.

## Local solver execution (MVP-14)

```bash
pump-viewer run --modflow model/mfsim.nam --exe mf6 --work-root ./runs
pump-viewer run --pmwin exported-model --namefile model.nam --exe mf2005 --open
pump-viewer run --gui
```

The run parent must be outside the model source directory. Use `--open` only when a graphical session is available. See `MF6_MVP_14.md` for supported inputs, diagnostics and error statuses.

## Structured VTK export

`pump-viewer vtk-export --pmwin /path/to/project --output /path/to/new-export` writes stored heads to VTU/PVD. For options and scientific limitations see [VTK Core](VTK_CORE.md). Output is not anonymized.
