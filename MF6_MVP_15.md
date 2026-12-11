# MVP-14.1 + MVP-15 — model diagnostics

Overlay on the accepted code tree plus MVP-12–14 (base e28c53f + overlays). Do not publish; version stays 0.10.0 beta.

## Runner verification correction

Both the official verifier and the existing integration test now match all 11 saved states by TOTIM, not binary record index. Two layers produce two records per time. Exact array equality and original-file hashes/mtimes are retained. The test `test_multilayer_runner_compare` exercises the verifier without FloPy.

## Diagnostics

CLI and GUI (Diagnostics action):

All coordinates and cell IDs (1-based layer,row,column or layer,cell2d) for flagged active cells at the selected saved state are in JSON. No nearest-time interpolation. Map shows one layer; select individual flag to inspect overlaps. GUI caps display tables at 5000 rows; export retains all. Background numerical analysis uses cooperative cancellation. Geometry uses the model's existing transform. PMWIN local coordinates unless the project has pump_viewer_georef.json or --georef is supplied. Thresholds: horizontal gradient (head difference / horizontal centre distance) >1 by default, absolute instantaneous domain budget discrepancy >1%, final recorded outer change >0.001 (screening only, not solver-specific convergence tolerance). Above top is informational, often normal in confined layers; below bottom is a warning, not proof of dryness. Exact HDRY/HNOFLO marker matches (including float32 representations); inactive cells excluded from problems; unknown markers remain unknown. Optional `--hdry` / `--hnoflo` accept explicit known marker values, no model files modified. Newly dry = valid in previous saved head state, HDRY now. Only horizontal neighbours, no vertical gradients; DISV connectivity from GRB. Budget and solver history cover all recorded steps, not only selected time. Listing/CSV auto-discovery is limited to root *.lst/*.list, output.dat, and *.csv with outer/ims in the filename. Use repeated `--listing` / `--ims-csv` for other filenames. No reported failure is not proof of convergence; absence of a readable budget is reported as unknown. MF6 budget uses existing saved CBC domain reader, not independently verified against listing. Classic PMWIN prefers listing. The PDF report now adds a diagnostics summary and a flagged-cell map (two extra pages); JSON includes full diagnostics. Existing test for a 7-page PMWIN report updated to expect 9 pages, not removed.

## Acceptance

```
unset PV_MF6_EXE PV_MF2005_EXE
QT_QPA_PLATFORM=cocoa PV_MVP15_SKIP_FULL=1 bash scripts/run_mvp15_checks.sh
```

Targets: prior Linux MVP-14.1 717/27/0 without GIS, 720/24/0 with GIS. New tests 14 total (13 IO, 1 GUI); Linux 14/0/0, full 731/27/0 or 734/24/0. Mac 12/2/0 new (two MF6 skips); previous GIS 23/9/0, PDF 9/2/0, runner 24/3/0. Full Mac counts depend on solver and optional fixtures. No new dependencies. Actual verification in author environment excludes GUI and solver; full acceptance pending on target environment.

