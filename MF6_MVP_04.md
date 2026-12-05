# MVP-04 — GWT concentrations (local candidate)

Base: 06843ab, reconstructed from 9dbe192 and MVP-01/02/03 overlays. Version remains 0.10.0 beta. No release or publication.

Scope: one GWF plus one GWT, one GWF6-GWT6 exchange, identical structured DIS geometry and active masks. Flow remains available when the concentration output fails validation; see GWT unavailable warning. The GWT OC filename is authoritative, regardless of extension. The indexed MF6 binary reader uses CONCENTRATION headers, not legacy MT3DMS UCN headers. Saved GWT time steps need not match saved GWF output steps; both are checked against TDIS. Units are model mass/volume (not automatically mg/L). Negative concentrations are not clipped. No transport mass budget, concentration baseline, standalone GWT/FMI, multiple species, DISV/DISU or ATS. The demo is synthetic, not a validated environmental model.

## Linux acceptance

From the repository root with MVP-03 installed, activate the existing environment. No dependency upgrade is necessary.

```bash
unzip -o ~/Downloads/PumpViewer_MF6-MVP-04.zip -d .
python -m pip install -e '.[test]' --no-deps
export PV_MF6_EXE="$(command -v mf6)"
DEMO="$(mktemp -d)/plume"
python scripts/generate_mf6_gwt_demo.py --output "$DEMO" --mf6 "$PV_MF6_EXE"
pump-viewer --modflow "$DEMO/mfsim.nam" --list-transport-components
pump-viewer --modflow "$DEMO/mfsim.nam" --data concentration --component solute --cell 1 6 4 --export-timeseries /tmp/pv-gwt-series.csv
QT_QPA_PLATFORM=offscreen python -m pytest -q tests/io/mf6 -rs
QT_QPA_PLATFORM=offscreen python -m pytest -q -rs
```

Expected 28 MF6 tests passed and 522 full passed / 23 skipped if the environment and external fixtures remain unchanged. New tests: 8 local cases, 1 real solver case. Expected demo: 400 cells, 20 saved states, TOTIM 5–100 days, positive final concentration at injection cell, inactive cells masked. The real solver test compares every saved frame to FloPy HeadFile(text='CONCENTRATION'), not MT3DMS UcnFile.

GUI (real desktop session):

```bash
pump-viewer --modflow "$DEMO/mfsim.nam"
```

Select Concentration in the quantity selector. A linked concentration window should open; inspect map, 3D, section, selected cell, time slider/playback, time-series plot. Check that the scalar title is concentration, not head, and that no water budget is presented as mass budget. Return to the flow window and check water budget. Send screenshots and pytest logs, exported CSV, and solver log on failure. Do not publish.

Historical MVP-01 limitations apply to GWF; this candidate adds only the specific coupled GWT case above. No macOS build has been verified for MVP-04.
