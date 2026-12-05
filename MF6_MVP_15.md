# MVP-14.1 + MVP-15 — model diagnostics

Overlay on the accepted code tree plus MVP-12–14 (base e28c53f + overlays). Do not publish; version stays 0.10.0 beta.

## Runner verification correction

Both the official verifier and the existing integration test now match all 11 saved states by TOTIM, not binary record index. Two layers produce two records per time. Exact array equality and original-file hashes/mtimes are retained. The test `test_multilayer_runner_compare` exercises the verifier without FloPy.

## Diagnostics

CLI and GUI (Diagnostics action):

```
pump-viewer diagnose --pmwin "$PROJECT" --totim 180 --layer 1 --output mm4.json --map mm4.png
pump-viewer diagnose --modflow /path/to/mfsim.nam --totim 11 --gradient 0.1 --discrepancy 1 --outer 0.001 --output diagnostics.json --map diagnostics.png
pump-viewer diagnose --modflow /path/to/mfsim.nam --disv --gui
```

All coordinates and cell IDs (1-based layer,row,column or layer,cell2d) for flagged active cells at the selected saved state are in JSON. No nearest-time interpolation. Map shows one layer; select individual flag to inspect overlaps. GUI caps display tables at 5000 rows; export retains all. Background numerical analysis uses cooperative cancellation. Geometry uses the model's existing transform. PMWIN local coordinates unless the project has pump_viewer_georef.json or --georef is supplied. Thresholds: horizontal gradient (head difference / horizontal centre distance) >1 by default, absolute instantaneous domain budget discrepancy >1%, final recorded outer change >0.001 (screening only, not solver-specific convergence tolerance). Above top is informational, often normal in confined layers; below bottom is a warning, not proof of dryness. Exact HDRY/HNOFLO marker matches (including float32 representations); inactive cells excluded from problems; unknown markers remain unknown. Optional `--hdry` / `--hnoflo` accept explicit known marker values, no model files modified. Newly dry = valid in previous saved head state, HDRY now. Only horizontal neighbours, no vertical gradients; DISV connectivity from GRB. Budget and solver history cover all recorded steps, not only selected time. Listing/CSV auto-discovery is limited to root *.lst/*.list, output.dat, and *.csv with outer/ims in the filename. Use repeated `--listing` / `--ims-csv` for other filenames. No reported failure is not proof of convergence; absence of a readable budget is reported as unknown. MF6 budget uses existing saved CBC domain reader, not independently verified against listing. Classic PMWIN prefers listing. The PDF report now adds a diagnostics summary and a flagged-cell map (two extra pages); JSON includes full diagnostics. Existing test for a 7-page PMWIN report updated to expect 9 pages, not removed.

## Acceptance

```
unzip -o ~/Downloads/PumpViewer_MF6-MVP-15.zip -d .
python -m pip install -e '.[test]' --no-deps
python -m pip check
git diff --check
export QT_QPA_PLATFORM=offscreen
export PV_MF6_EXE="$(command -v mf6)"
bash scripts/run_mvp15_checks.sh
# GIS-enabled and real mm4:
PV_MVP12_REQUIRE_GIS=1 PV_MVP12_RSS=1 bash scripts/run_mvp15_checks.sh "$PROJECT"
```

The script invokes MVP-14 with full pytest deferred, verifies synthetic PMWIN (11 active cells, two budgets 10/10, zero discrepancy), analytical DIS/DISV (8 valid cells, 10 horizontal edges, all eight flagged at threshold 0.09, gradient 0.1, zero dry/elevation flags, near-zero budget discrepancy), and actual rerun (11 budget steps and 11 outer diagnostic states). If an mm4 project is passed, expect shape 5×208×209, TOTIM 180, 180 budget steps, last listing discrepancy -0.03%, and PDF with new section; no expected cell flag counts inferred from absent data. All generated files go to a temp evidence directory. Mac without mf6 and GIS:

```
unset PV_MF6_EXE PV_MF2005_EXE
QT_QPA_PLATFORM=cocoa PV_MVP15_SKIP_FULL=1 bash scripts/run_mvp15_checks.sh
```

Targets: prior Linux MVP-14.1 717/27/0 without GIS, 720/24/0 with GIS. New tests 14 total (13 IO, 1 GUI); Linux 14/0/0, full 731/27/0 or 734/24/0. Mac 12/2/0 new (two MF6 skips); previous GIS 23/9/0, PDF 9/2/0, runner 24/3/0. Full Mac counts depend on solver and optional fixtures. No new dependencies. Actual verification in author environment excludes GUI and solver; full acceptance pending on target environment.
