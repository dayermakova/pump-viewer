# Pump Viewer 0.10.0 beta — MVP-12.1 + MVP-13 (local)

Base: `e28c53f` with unmodified MVP-12 applied. This overlay contains only new
and changed files. No publishing or version change. Reconstructed from
`9dbe192` plus the original MVP-01–12 overlays.

## Apply and verify

```bash
unzip -o ~/Downloads/PumpViewer_MF6-MVP-13.zip -d .
python -m pip install -e '.[test]' --no-deps
python -m pip check
export PV_MF6_EXE="$(command -v mf6)"
export QT_QPA_PLATFORM=offscreen
git diff --check
bash scripts/run_mvp13_checks.sh
```

This runs the seven previous GIS exports, the PMWIN fixture reader comparison,
then TWRI/transient/DISV reports, numerical acceptance assertions and the
full suite once. For a real PMWIN benchmark include the project as an argument.
Optional GIS check (install the known wheels in the GIS-enabled environment):

```bash
python -m pip install 'pyshp==3.1.11' 'pyproj==3.8.0' 'rasterio==1.5.2'
PV_MVP12_REQUIRE_GIS=1 PV_MVP12_RSS=1 bash scripts/run_mvp13_checks.sh "$PROJECT"
```

No new dependencies for PDF. Matplotlib is already required. An explicit
request to reproject or produce an unavailable optional format still returns a
clear error, rather than silently returning incorrect coordinates or promising
an output it did not create. Native same-CRS GeoJSON/PNG needs none of these
optional packages. To test without GIS, use the separate existing no-GIS venv.

Expected previous GIS suite: 29 passed/3 skipped without GIS, 32 passed with
GIS. To isolate the MVP-12.1 baseline (excluding newly added tests):

```bash
python -m pytest -q -rs --ignore=tests/io/reports --ignore=tests/ui/test_mvp13_gui.py
```

Expected baseline: 680/26/0 without GIS; 683/23/0 with GIS. New tests: 9 IO
(including CRS regressions, two real solver tests) + 2 GUI. Expected combined
full suite: 691/26/0 without GIS, 694/23/0 with GIS, subject to identical solver,
fixture and GUI availability. These are targets, not verified full-suite counts.

## Report

The report is a PDF plus a same-stem JSON manifest containing actual sections,
saved TOTIM, source/quantity metadata, numerical summaries and explicit omitted
sections. Missing baseline, zones or observations is not treated as zero data.
If a requested file is invalid, report generation fails before publishing the
output. Existing PDFs or sidecars are not overwritten.

Example (use the evidence directory printed by the combined check):

```bash
D="$W/models/transient"
pump-viewer report --modflow "$D/mfsim.nam" --baseline "$D/baseline.npz" \
  --zones "$D/zones.npy" --observations "$D/measurements.csv" \
  --obs-output "$D/transient.obs.csv" --totim 11 --section-row 6 \
  --output /tmp/transient-report.pdf
```

`--gui` replaces `--output`. The PDF Report button opens this dialog from the
structured and DISV viewers. The worker runs off the GUI thread with progress
and cooperative cancellation. No Qt PDF module is needed; PDF generation
uses Matplotlib PdfPages. The frozen macOS app should be smoke-tested after
rebuild; this is not a binary release.

For DISV use `--disv --section-line X1 Y1 X2 Y2` in model/world coordinates;
without an explicit line a section along the model X direction is attempted.
For structured grids use `--section-row` (default: central row).
If no TOTIM is specified, the last saved head state is used. A time series is
computed over saved states with no interpolation. Mean is unweighted over
valid cells, not area/volume weighted. A DISV drawdown baseline is another
compatible project; `--baseline-time` is needed for a multi-state reference.
Structured baselines follow existing explicit single-state NPZ/HDS contract.

Calibration uses independent measurements; native MF6 OBS is only a calculated
series used for cross-checking. Calibration statistics cover all valid pairs;
when the requested map time/layer has no measurements, the residual map uses
an explicitly labeled measured time/layer instead. Budget tables contain saved
rates, not reconstructed cumulative flows. Unsupported zonal terms and missing
requested data still cause an error rather than producing a misleading balance.

## Expected report checks

TWRI 4 pairs, 1 saved state, missing drawdown explicitly documented; transient
44 pairs, 11 saved states, drawdown from first steady state. DISV B 4 pairs,
1 state, explicit A reference, head 5–11 m, drawdown -3–0 m, zone 1→2 = 2 m³/day.
All synthetic observation sets have ME≈0, MAE 0.2 m, RMSE sqrt(0.05) m, no excluded
pairs. Three PDFs and three JSON manifests; page count checked against manifest.
PMWIN unit fixture verifies 3 m drawdown, domain rates 10/10 and zone transfer 4.

## RSS conclusion (MVP-12 measurements supplied by operator)

Matched +FloPy peak: Darwin 364.73 MiB; Linux 227.10 MiB. Without FloPy:
312.55 and 133.54 MiB. Before/after importing FloPy changes current RSS by
about 81/93 MiB respectively. During paired checks, +FloPy current RSS grows
from 127.6 to 360.3 MiB on Mac and 125.7 to 196.9 MiB on Linux. Current RSS
remains high after closing on Mac; the high-water mark cannot decrease at all.
The benchmark includes two result caches (~62.6 MiB combined at the reported
peak), independently read full-frame references, equality-check temporaries,
CBC full-record verification and native allocator/OS behavior. The stage
samples do not isolate mmap versus reference allocation versus cache retention.
No evidence here proves a persistent leak. Do not raise the 512 MiB gate or
remove exact reference checks to make the benchmark look better. Profile a
repeatable same-process open/read/close stress test and separate cold reference
allocation from production GUI memory before optimizing; if needed, compare
reference frames in bounded chunks or in a separate worker while retaining
independent exact equivalence. No reader change in this overlay.

## Overlay contents

- `src/pump_viewer/io/gis/source.py`, `formats.py` — CRS fix.
- `src/pump_viewer/ui/gis_dialog.py` — laptop-friendly controls.
- `src/pump_viewer/io/reports/__init__.py`, `engine.py` — report calculations and PDF writer.
- `src/pump_viewer/report_cli.py`, `cli.py` — report command.
- `src/pump_viewer/ui/report_dialog.py`, `main_window.py`, `disv_dialog.py` — report GUI.
- `scripts/generate_mvp13_report_demos.py`, `check_mvp13_reports.py`, `run_mvp13_checks.sh`, `run_mvp12_checks.sh` — acceptance.
- `tests/io/reports/test_mvp13_report.py`, `tests/ui/test_mvp13_gui.py` — 11 new test cases.
- `README.md`, `README.ru.md`, `CHANGELOG.md`, `CLI_REFERENCE.md`, `MF6_MVP_12.md`, `MF6_MVP_13.md` — documentation.

Local validation: 208 passed / 49 skipped on the selected IO regression suite;
31 passed / 9 skipped on GIS and report tests. A PMWIN test produced a valid
15-page PDF (page count independently checked). This environment has no FloPy,
mf6, PySide6 or VTK; the real solver tests, GUI tests and complete acceptance
runner still need the operator's stack. No claim of full green acceptance.
