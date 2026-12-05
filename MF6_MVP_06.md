# MF6-MVP-06 — local 0.10.0 beta candidate

Apply only over MVP-05. No publication or version bump. MVP-05 reported 41 MF6 and 12 MT3DMS tests passing, six spatial exports passing, and one full-suite GUI release failure (536 passed, 23 skipped, 1 failed). The new patch keeps the original failing test unchanged.

## Changes

- VTK observer callbacks use weak bound-method references and are explicitly removed before closing plotters. Stop render/label/playback timers, detach picking and legend callbacks; join frame workers, cancel pending cached deliveries and clear stale references/queued completions. Linked windows remove themselves from the flow registry and release controller back-references. No test exclusion or sleep-based workaround.
- `pump-viewer compare` compares B minus A at a common saved TOTIM, on a matching structured DIS grid. Geometry, origin, rotation and time units must match exactly; no resampling. A and B may have different active masks; statistics and map include only cells valid in both. Drawdown = explicit steady baseline minus head for each scenario. GWT reads the chosen component's own UCN time axis. Confirm the same species and concentration units yourself; these cannot be independently inferred from a model's UCN.
- Map uses local model coordinates, first row at top (no CRS reprojection), nonuniform cell widths, symmetric diverging `RdBu_r` scale (negative blue, positive red, masked gray). Scale is fixed within one export, recomputed per layer/TOTIM on refresh. If all differences are zero, display limits are ±1 in quantity units. JSON contains both layer and all-layer unweighted cell statistics (min/max/mean/RMS/count), exclusions, units, actual saved times and provenance. No interpolation or zone/volume weighting. One layer per PNG; no comparison 3D, section, animation or mass budget in this cycle. GUI refresh is synchronous; intended for small/medium DIS models, no large-model speed claim.
- Separate GUI dialog: **Compare MF6 scenarios** in the main toolbar; or `pump-viewer compare ... --gui`. Select A/B, quantity, saved time, 1-based layer, component and explicit baselines where needed; click Compare / refresh. Export uses the same numerical result and map renderer as CLI.
- Matplotlib is now a direct dependency (already required by FloPy); no new package installation should be needed in the established environment.

## One command acceptance on Linux

From the repository root, activate the existing Python 3.13 environment:

```bash
unzip -o ~/Downloads/PumpViewer_MF6-MVP-06.zip -d .
python -m pip install -e '.[test]' --no-deps
python -m pip check
export PV_MF6_EXE="$(command -v mf6)"
git diff --check
bash scripts/run_mvp06_checks.sh
```

The script uses a new temporary directory and prints its exact path. It generates/solves four cases with FloPy 3.12.0 and MF6 6.8.2, exports three maps with JSON, checks expected signs/masks and runs tests. Existing demos are not overwritten. A failing command stops the script, preserving logs and output.

Expected: MF6 54 passed; targeted GUI 4 passed; full 553 passed, 23 skipped, 0 failed on the same environment with PV_MF6_EXE set. These are targets, not a measured result on the target stack. No additional skips are expected.

## Manual commands (if needed)

```bash
D="$(mktemp -d)/models"
python scripts/generate_mf6_comparison_demos.py --output "$D" --mf6 "$PV_MF6_EXE"
pump-viewer compare --a "$D/transient-a/mfsim.nam" --b "$D/transient-b/mfsim.nam" --kind head --totim 11 --layer 1 --export-map /tmp/pv-delta-head.png
pump-viewer compare --a "$D/transient-a/mfsim.nam" --b "$D/transient-b/mfsim.nam" --kind drawdown --baseline-a "$D/transient-a/baseline.npz" --baseline-b "$D/transient-b/baseline.npz" --totim 11 --layer 1 --export-map /tmp/pv-delta-drawdown.png
pump-viewer compare --a "$D/plume-a/mfsim.nam" --b "$D/plume-b/mfsim.nam" --kind concentration --component solute --totim 100 --layer 1 --export-map /tmp/pv-delta-concentration.png
unset QT_QPA_PLATFORM
pump-viewer compare --a "$D/plume-a/mfsim.nam" --b "$D/plume-b/mfsim.nam" --kind concentration --component solute --totim 100 --gui
```

The four synthetic cases use existing validated model definitions. Transient A/B pump at −300/−600 m³/day, respectively, and each has a computed first-period steady baseline. Plume A/B use injection concentration 100/200 model units at unchanged 10 m³/day. Head B−A should be nonpositive around pumping; drawdown and plume differences should be positive near their sources. Test integration compares actual results with FloPy directly, not just expected signs.

## Mac

For frozen app verification, rebuild with the established PyInstaller 6.16 local build instructions from MVP-03 after transferring the new source. Reuse the generated cases (no solver needed to read results). Example in a normal graphical session:

```bash
unset QT_QPA_PLATFORM
"$APP/Contents/MacOS/PumpViewer" compare --a "$D/plume-a/mfsim.nam" --b "$D/plume-b/mfsim.nam" --kind concentration --component solute --totim 100 --gui
```

Verify the dialog changes between head/drawdown/concentration and layers/times, rejects mismatches, exports valid PNG/JSON, and linked concentration windows repeatedly open and close without lingering entries or Python callbacks. Keep publication on hold. GUI release behavior and real MF6 solver acceptance require target environment testing; these have not been independently executed in the development sandbox.
