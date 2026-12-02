# MVP-10 — MODPATH 7 + DISV laptop layout

Overlay on accepted MVP-09 (`cf0b28b`, reconstructed from public 9dbe192 and MVP-01 through MVP-09). Version remains 0.10.0 beta. Local use only.

## Install and test

```bash
unzip -o ~/Downloads/PumpViewer_MF6-MVP-10.zip -d .
python -m pip install -e '.[test]' --no-deps
python -m pip check
git diff --check
export PV_MF6_EXE="$(command -v mf6)"
# Optional: export PV_MP7_EXE="$(command -v mp7)"
bash scripts/run_mvp10_checks.sh
```

The script always tests synthetic native-format MP7 files. With MF6 it tests DIS and DISV overlays; with mp7 (or mpath7) it also attempts a real MF6+MODPATH simulation with an extraction well at node 4. Failure from an available solver is not silently replaced by synthetic success. Optional installation:

```bash
mkdir -p "$HOME/.local/bin"
python -c 'from pathlib import Path; from flopy.utils import get_modflow; get_modflow(Path.home()/".local/bin", subset="mp7")'
export PATH="$HOME/.local/bin:$PATH"
export PV_MP7_EXE="$(command -v mp7 || command -v mpath7)"
```

Official references: https://github.com/MODFLOW-ORG/modpath-v7 and https://github.com/MODFLOW-ORG/executables/releases. Solver compatibility has not been verified locally. No executable bundled.

## Commands

`W` is the evidence directory printed by the run script. `D="$W/models/synthetic"`.

```bash
pump-viewer modpath --pathline "$D/demo.mppth" --endpoint "$D/demo.mpend" \
  --timeseries "$D/demo.timeseries" --well-node 4 --groups 1 \
  --isochrones 5 10 20 --time-unit days --export "$W/manual"
```

Add `--modflow "$W/models/dis/mfsim.nam"` or `--modflow "$W/models/disv/a/mfsim.nam"` for grid outlines and sampled contributing-cell overlay. Use `--coordinates world` if file XY is already georeferenced; default is model-local XY transformed using the selected grid. Grid is optional. CSV coordinates remain original file coordinates. Caller must match the particle files with the flow project. Time unit is a supplied label, not a conversion.

`--source timeseries` displays saved samples instead of full pathlines. An endpoint file alone is supported (no fabricated trajectories). `--statuses` filters raw MP7 endpoint status codes; interpret these using the MP7 version and run settings. Group and node IDs use one-based file numbering. Node is global across layers; plan projections may overlap.

GUI: replace `--export "$W/manual"` with `--gui` in a graphical session after `unset QT_QPA_PLATFORM`. Toolbar also has MODPATH 7. Dialog offers Map and 3D tabs, filters and export. 3D uses interactive Matplotlib, not the existing PyVista block. DISV viewer now uses a horizontal splitter, scrollable controls and aspect-preserving canvas resize; numerical DISV code unchanged.

## Acceptance and limitations

Synthetic files contain 3 particles in 2 groups. Group 1 and node 4 select 2 particles, 6 saved points, travel times 10 and 20 days (mean 15), sampled isochrone counts 2/2/1 at 5/10/20 days. Both input sources yield identical results. These are authored fixture values, not actual solver results. Real solver and overlay outputs are tested separately. Real DISV tracking is not run in this cycle.

Capture cells are a sampled set, not a continuous capture-zone polygon or well-specific proof of capture. Forward tracking selects final node; backward selects initial node. Forward travel-time markers count backwards from selected terminal clock; backward from release. Without a selected node, elapsed time is relative to release or first saved sample when endpoint unavailable. Markers are linearly interpolated on recorded segments, never extrapolated. Sparse seeds, multiple sinks, weak sink settings, stopped/stranded particles and coarse sampling affect interpretation. Select appropriate endpoint status codes and verify that the node actually contains the intended well. Not a replacement for particle tracking or capture-zone delineation. Only ASCII MODPATH 7 output supported; no MODPATH 5/6 or MF6 PRT.

Per source: map.png, 3d.png, modpath.json, tracks.csv, endpoints.csv, isochrones.csv, capture_cells.csv. Run script checks 4 PNG + 2 JSON + 8 CSV for synthetic exports, then separate overlay and real-solver outputs if available.

Targets: 19 MODPATH tests (including independent FloPy reader comparison), 3 targeted GUI tests (existing DISV, new DISV size, new MODPATH tabs); full pytest 628 passed / 23 skipped / 0 failed. These are targets, not already executed full tests. Without FloPy, independent comparison skips. GUI needs PySide6/pytest-qt.
