# MVP-07 — head calibration (0.10.0 beta)

Overlay on MVP-06 / 9c583f6. No publication or version bump. Reconstructed base from the public 9dbe192 archive and overlays 01–06; no independent copy of the exact local commit.

## Measurement contract

UTF-8 CSV: `id,layer,row,column,totim,observed`. Indices 1-based, head in metres, TOTIM in native model time units. One fixed cell per site. No interpolation or nearest-time substitution. Each valid pair has equal weight; repeated measurements at different times count separately. Residual = calculated minus observed. ME is signed, MAE absolute, RMSE quadratic; NRMSE = 100 × RMSE / (max observed − min observed), percent, null if range zero. Inactive, dry, missing and unsaved times excluded with explicit status in CSV; malformed IDs, out-of-grid indices and duplicate ID/time rejected. Map shows point residuals for one time and layer (not a spatial interpolation). Coordinates are local grid metres, row 1 north; no GIS reprojection. Series shows observation times only; unmatched calculated points are gaps. Sites in the same cell may overlap on the map.

MF6 continuous OBS output CSV (`time,well_a,...`) is **calculated**, never field measurements. Supply independent measured CSV and match its IDs to OBS column names (case-insensitive). OBS values must agree with saved HEAD for the explicitly mapped cell; other OBS types are not supported. Native OBS input package parsing and mapping are not automated. PMWIN works with the same measured CSV using `--pmwin`; native binary head observation records only expose locations in the existing parser, not verified measured values, so automatic decoding is deferred.

## Run

```bash
unzip -o ~/Downloads/PumpViewer_MF6-MVP-07.zip -d .
python -m pip install -e '.[test]' --no-deps
export PV_MF6_EXE="$(command -v mf6)"
git diff --check
bash scripts/run_mvp07_checks.sh
```

Generator solves TWRI (seconds, TOTIM 86400) and transient (days, TOTIM 1–11), each with four head observation sites. Additive synthetic measurement errors are −0.1,+0.1,−0.3,+0.3 m at each time. Expected ME=0, MAE=.2 m, RMSE=sqrt(.05)=.22360679775 m; N=4 and 44 respectively. NRMSE depends on actual head range. These are synthetic acceptance fixtures, not independent validation of a groundwater model.

GUI example (D is generated models directory):

```bash
unset QT_QPA_PLATFORM
pump-viewer calibrate --modflow "$D/transient/mfsim.nam" --observations "$D/transient/measurements.csv" --obs-output "$D/transient/transient.obs.csv" --totim 11 --layer 1 --site well_a --gui
```

Omit `--obs-output` to use binary heads directly. Main toolbar also has Calibration. Use Calculate / refresh then select scatter, map or timeseries; select plot again after changing map/site settings or use refresh. Export writes scatter.png, map.png, timeseries.png, calibration.json, pairs.csv to selected directory (same names overwrite). Use a new directory for each run. PMWIN: replace `--modflow ...` with `--pmwin /path/to/project` and omit `--obs-output`.

Expected new tests 12 passed (11 core including real solver, 1 GUI); full 565 passed / 23 skipped / 0 failed on unchanged user environment. No new dependencies. Local environment lacks FloPy, Qt and mf6; native solver and GUI acceptance are pending.
