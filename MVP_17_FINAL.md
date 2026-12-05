# Pump Viewer 0.10.0 beta — final PMWIN desktop workflow

Overlay for local 0a6bd0c (MVP-01–16.1). No new tests, acceptance stages, mandatory dependencies or publication. This patch changes the desktop workflow, not the underlying MODFLOW results. Source reference data are never written back.

## Build on the Mac (once)

From the existing source checkout/copy, in the same arm64 build venv as cycle 16.1:

```bash
unzip -o ~/Downloads/PumpViewer_MF6-MVP-17-final.zip -d .
WORK=$(mktemp -d "${TMPDIR:-/tmp}/pv-final.XXXXXXXX")
python -m PyInstaller --noconfirm --clean --distpath "$WORK/dist" --workpath "$WORK/work" build/pump_viewer.spec
APP="$WORK/dist/PumpViewer.app"
codesign --force --sign - --timestamp=none "$APP"
codesign --verify --deep --strict "$APP"
open "$APP"
```

This builds without the acceptance orchestrator. Do not replace /Applications/PumpViewer.app automatically. Copy the new app to a separate permanent folder before deleting WORK. No notarization.

## Manual workflow (no Terminal required)

1. Open the newly built app in Finder. Choose **File → Open PMWIN folder…**, or drag the calculated folder onto the open window. Select the folder containing `discret.dat`, `bas.dat` and `heads.dat` (or `last_heads.bin`). A single qualifying direct subfolder is also accepted. The window appears before model I/O, with a cancellable progress dialog for grid and head loading. The first map uses the displayed frame’s provisional colour range, explicitly labelled until the exact fixed range is ready. 3D preparation follows the first map; the budget is indexed when requested, not at startup. The model opens at the latest saved TOTIM; for mm4 expect 5 layers, 180 stored steps, TOTIM 180. No external solver is needed.
2. **Data → Head**, select L1–L5 in the layer control. The map and 3D block show saved head values. Rotate the block with the mouse; use the layer controls in View / Layers for visibility and opacity. Full numerical results are retained; the 3D geometry still uses the existing LOD. View bottom-panel actions restore panels hidden at startup.
3. **Data → Drawdown vs first saved (Δh)**. This is h(first saved TOTIM) − h(current TOTIM), not a natural/pre-pumping baseline. The first step has zero difference wherever valid. Move the slider; Play becomes available after fixed scale and 3D preparation; contours are temporarily omitted during guided playback, restored on pause. For engineering drawdown using independently supplied natural heads, use **File → Open PMWIN with reference heads…** and select that file.
4. **Analysis → Observations / cell time series**. Select a point; magenta markers denote observation locations, the chart is the saved calculated head series. If no single-layer point is available, choose a grid cell and use Plot time series. Actual measured heads, if available separately, can be imported with **Analysis → Import measured heads CSV…** (`id,layer,row,column,totim,observed`, indices 1-based). No measurement is fabricated. **Analysis → Wells / drains at displayed step** shows nonzero saved WEL and DRN net-flux cells, orange and teal respectively, only for the selected layer/time; these are not well IDs. No WEL flow record means no WEL cells can be identified from CBC. Markers clear when changing layer/time.
5. **Analysis → Water budget**. Entire model, selected saved step. Inspect IN/OUT, difference, chart, and available CBC layer/zone scopes; export CSV/PNG if needed. For mm4 previously confirmed latest listing discrepancy −0.03%, DRN out ~507.9385 m³/day. Zone Budget needs a zone map; do not infer engineering zones without one.
6. **Analysis → Contours / GIS**. The map starts loading automatically for the currently displayed layer/time/quantity; change step and Preview map if desired. Export native PNG/GeoJSON without GIS extras. No CRS is inferred for an ungeoreferenced PMWIN project.
7. **Analysis → Diagnostics**. The analysis starts automatically. Select `dry` in the flag selector to inspect dry cells; warnings/errors precede above-top informational entries. The table retains up to 5000 rows; export JSON for all. Previous mm4 evidence: 13 dry cells, 180 budget steps, maximum absolute listing discrepancy 0.03%. Map shows the selected layer only. An above-top head alone is not proof of an error.
8. **Analysis → PDF Report → Generate PDF…**. Project, displayed TOTIM, layer, reference, contour step and section row are populated. Choose an output outside the project. Open saved PDF after completion. Missing measured data/zones are explicitly noted; no dummy measurements or engineering zones are generated. First-saved reference includes its provenance in report and drawdown map.
9. **Export → Export map PNG / Export 3D PNG / Export section PNG**. For a section, select View → Vertical section and choose row/column first. Choose output outside project. **Export → Export animation / video…** defaults to Map, 720p, 15 FPS, 12 seconds, all saved times, no camera orbit or particles. MP4 uses an existing H.264-capable FFmpeg (standard Homebrew/MacPorts locations also detected from Finder; Browse permits explicit selection). If unavailable, choose GIF; PNG sequence remains available. Export uses a separate worker; progress/cancel in dialog. 3D/combined video is available but more expensive. No external encoder is shipped by this patch.

## What changed

- One-action PMWIN opening, drop support, latest state, source provenance for all downstream dialogs and video; clean File/Analysis/View/Export menus.
- Explicit first-saved relative drawdown; independent baseline remains selectable. Fixed scales prepared in background, hidden budget/section work deferred, no contour rebuild during playback.
- Observation and measured CSV workflow, CBC flow-cell markers, meaningful selection and charts.
- Current state transferred into GIS, Diagnostics, PDF; automatic preview, prioritized diagnostics, direct PDF opening.
- Finder-safe FFmpeg lookup and practical video defaults; exports include reference provenance.

## Limits of this delivery

The supplied cycle 16.1 archive contains acceptance evidence and small fixtures, not the full mm4 input/result directory. macOS, Qt/PyVista GUI and frozen video export cannot be executed in this development environment. The exact numerical first-saved reference and GIS drawdown were checked on the existing small PMWIN fixture; no pytest run or new stages. Python source compiles and whitespace was checked. Actual mm4 timings, the new application UI and video output must be confirmed by the requested manual walk-through. The 17.1 correction below supersedes the earlier startup and test-file notes. This is a patch, not a rebuilt or published app.

## MVP-17.1 — startup correction

Apply `PumpViewer_MF6-MVP-17.1.zip` over MVP-17-final (do not reapply the previous archive). Rebuild using the commands above, replacing the unzip filename with the new archive.

- File, drop and interactive `--pmwin` now use the same opening route; default is the last saved TOTIM. Explicit `--totim` still overrides it. Batch export defaults are unchanged.
- Validate indexed HDS layout rather than decoding every saved frame to validate shape. Source SHA256 is retained. Prepare fixed ranges separately from frame reads; the preliminary legend is labelled and playback/export still require the appropriate fixed scale. Open Water budget or Wells / drains to load CBC on demand.
- FFmpeg absence test mocks the standard installation paths without changing production discovery. Two existing startup tests are adapted to the common guided route. No additional tests or stages.
- Manual check: launch `open -n "$APP" --args --pmwin "$PROJECT"` (PROJECT is the mm4 folder). Observe the shell before model loading, first map with Frame 180 / 180 and TOTIM 180, subsequent 3D and fixed colour scale, then request Water budget. Repeat via File menu without arguments. Measure wall time to shell and first populated map separately.
- Estimated target on local SSD: first map within 10–30 seconds from launch; this is not a measured native Mac result. Heavy 3D assembly still uses the GUI thread after the first map. Actual full mm4 and native Qt/PyVista were unavailable for this correction.
- Mac full pytest target remains 711 passed / 51 skipped / 0 failed. No new test cases.
