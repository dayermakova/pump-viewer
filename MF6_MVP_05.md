# MVP-05 — GWT PNG exports and direct GUI startup

Local candidate only; version remains 0.10.0 beta. Base reconstructed from the public 9dbe192 archive plus MVP-01/02/03/04 overlays. No dependency or solver changes. Do not publish.

## Changes

- Stop the contour-label timer before closing VTK/Qt windows and ignore queued callbacks after shutdown. Obtain the current render size from VTK, with a legacy Plotter property fallback; skip relabeling if no drawable exists. Keep relabeling on zoom/pan while a drawable exists.
- `--data concentration` and `--mode concentration` are equivalent. With PNG export options, select an exact saved **transport** TOTIM and use the existing offscreen map/3D and QImage section renderers. Without export or inventory options, open the linked concentration window directly, with the original Head window available behind it.
- Concentration PNG sidecars identify the component, `data_mode`, concentration units and actual transport time; concentration section diagnostics use concentration-specific field names rather than head/elevation comparisons. The physical UCN values are not modified. No mass-budget or concentration animation export is added.
- Fixed per-layer map and robust section colour scales across saved transport frames, with `--block-scale map|full` and `--block-scope all|selected`. Section lines and layer indices are 1-based. Manual drawdown scale settings and section-statistics-only commands are not supported in concentration mode. Supply `--section-row`, `--section-column` or `--section-segment` with `--export-section`. If no `--totim` is given, use the first saved transport frame. Missing component, missing time or invalid geometry is an error, not success without output.

## Linux acceptance (existing environment, existing calculated plume)

```bash
unzip -o ~/Downloads/PumpViewer_MF6-MVP-05.zip -d .
python -m pip install -e '.[test]' --no-deps
export PV_MF6_EXE="$(command -v mf6)"
export QT_QPA_PLATFORM=offscreen
python -m pytest -q tests/io/mf6 -rs
python -m pytest -q tests/io/mt3dms -rs
python -m pytest -q tests/ui/test_mvp05_gui.py tests/ui/test_v1_stage9_6_gui.py::test_rc01_colour_bar_has_own_band_at_any_zoom -rs
python -m pytest -q -rs
```

Expected with the same environment/fixtures as cycle 4: MF6 41 passed, MT3DMS 12 passed, targeted UI 3 passed, full 537 passed / 23 skipped / 0 failed. These are acceptance targets, not a full test run performed in the patch author's environment. Actual local selective run: 96 passed / 23 skipped / 0 failed (MF6, MODFLOW, Budget and `tests/build/test_k_polish.py`); native GUI, actual PNG rendering and real FloPy/mf6 tests were not run because their dependencies are absent.

Set `DEMO` to the existing calculated plume directory containing `mfsim.nam` and `solute.ucn`. No need to recalculate. Then:

```bash
OUT="$(mktemp -d)"
for t in 50 100; do
  pump-viewer --modflow "$DEMO/mfsim.nam" --data concentration --component solute \
    --totim "$t" --layer 1 --export-map "$OUT/map-$t.png" \
    --export-3d "$OUT/block-$t.png" --section-row 6 --export-section "$OUT/section-$t.png" || exit 1
done
python scripts/check_mf6_gwt_exports.py "$OUT"
```

Expect six non-empty PNGs and six JSON sidecars, with `component_id=solute`, `data_mode=concentration`, `quantity_units=model units (mass/volume)`, and actual TOTIM 50 or 100. Time indices are 9 and 19 in this 20-frame plume. Map and block colour ranges should be unchanged across both times, as should the robust section range. Inspect screenshots visually; file/metadata checks alone do not prove visually correct rendering.

For GUI in a real desktop session (not Qt offscreen):

```bash
unset QT_QPA_PLATFORM
pump-viewer --modflow "$DEMO/mfsim.nam" --mode concentration --component solute --totim 100
```

The linked window should immediately show concentration, L1, final frame TOTIM 100. Head is available in its original window. Closing linked windows or the flow window must not emit a delayed contour exception. On Mac, rebuild the app from the updated source using the MVP-03 local PyInstaller procedure before testing the new flags; an older frozen executable is unchanged by an overlay on source.

Optional native GUI startup smoke (no animation export):

```bash
pump-viewer --modflow "$DEMO/mfsim.nam" --mode concentration --component solute --totim 100 \
  --gui-smoke "$OUT/gwt-gui.json" --gui-smoke-no-export
```

Check report `gui_start` title contains `MF6 GWT concentration`, `time_index=19`, and result PASS. Check the actual screenshot and manually inspect map, block and section; offscreen Qt with no OpenGL framebuffer is not a GUI acceptance test.

After successful checks, stage only intended files; `git diff --cached --check` and `python scripts/verify_public_release.py` should pass. No push, tags, release or binary distribution.
