# Structured scientific VTK export

The GUI and headless CLI export stored MODFLOW DIS heads and optional drawdown to a new directory containing VTU frames, `model.pvd`, `metadata.json`, and `export-summary.json`. No solver, OpenGL context or video encoder is used by the numerical CLI. The export directory is **not anonymized**: do not publish model names, reference files, coordinates, warnings, hashes or results without authorization. Use a synthetic model for public examples. Keep real inputs and acceptance evidence outside the checkout.

## Usage

```sh
pump-viewer vtk-export --pmwin /path/to/project --output /path/to/new-export
pump-viewer vtk-export --modflow /path/to/mfsim.nam --baseline @first-saved --fields head drawdown --index 0 --output /path/to/new-reference-export
```

The parent directory must exist; destination files, directories and symlinks are never replaced. Options include `--layers` (one-based), `--stride`, `--start-totim`, `--end-totim`, `--totim` (exact saved value), `--index` (zero-based), `--encoding binary|ascii`, and `--compression zlib|none`. Index and exact TOTIM cannot be combined with range/stride. `--baseline` supports external NPZ (`natural_heads`), single-state binary HEAD and explicit saved/initial states. External geometry and units are user assertions, not independently verified. An unknown PMWIN dry marker is not inferred; finite hydraulic heads with `|h| >= 1e20` are excluded from display, drawdown and VTK validity as missing unless they match a confirmed HDRY. Raw input values are unchanged. Pass `--hdry` only with independently confirmed solver evidence. The PMWIN adapter also accepts explicit `hdry` via its Python API. Literal SS flags alone are not certified steady conditions. In GUI use File → Export time series to VTK; unknown markers are flagged, and the optional HDRY override accepts a finite number or can be left blank to use model metadata. The override applies only to the export and its reference; it does not change the open model. The adapter/CLI also accepts an explicit marker. Never assume an unknown marker is a valid physical head.

## Scientific and operational limitations

- D-01: preserve exact physical per-cell top/bottom and share exactly coincident vertices only. Adjacent columns with unequal elevations can be topologically disconnected; connectivity/surface filters may expose internal faces.
- D-02: zero-thickness cells remain `geometry_valid=0`; exclude them from volume calculations. Head validity is independent of geometry validity.
- D-03: dry/inactive/missing masks can overlap; marker matching accepts the existing Float32 representation as well as the supplied marker. Count dry active cells with both masks. The conservative hydraulic-head safety screen at `|h| >= 1e20` is not a dry-marker inference; excluded unconfirmed values are missing, not dry. Confirmed markers still use exact matching. Non-head quantities keep their own validity rules.
- D-04: MF6 structured adapter accepts metres only; no DISV/DISU export. PMWIN unspecified units retain the stated model convention. Unknown units are not certified for drawdown.
- D-05: trusted local inputs and parent directories only; no sandbox. Exclusive same-filesystem rename is required. Cancellation occurs at safe checkpoints; native NumPy/VTK calls cannot be interrupted immediately. Abrupt process termination may leave a private partial directory; inspect it before removing. No crash-durability guarantee.

Coordinates are Float64, source C-order cell IDs are zero-based, layer/row/column one-based. Actual saved TOTIM and TimeValue are recorded. Drawdown = fixed reference minus current head; invalid results are NaN. No interpolation or vertical exaggeration. The writer reopens every VTU and checks arrays and counts; independent acceptance compares input data and exported vertices. Source identity is checked before export and publication; MF6 directory inventory is conservative and not independently complete for external files outside the directory. A RAM estimate is a planning aid, not a bound; allow additional memory for the viewer and VTK read-back. Use selected layers/time steps for large models.

## Acceptance (developer environment)

```sh
python -m pip install -e '.[test]'
python scripts/check_vtk_acceptance.py
python scripts/check_vtk_acceptance.py --strict
python -m pytest -q
```

For independently checking an actual private export, pass `--pmwin` or `--modflow`, `--pvd`, and the same explicitly selected `--baseline` / `--hdry` if applicable. Do not copy any results into the repository. The checker verifies each selected frame against the input, not just exported arrays, and independently rejects a valid-flagged head or reference with `|h| >= 1e20`. For a GUI override, supply the same confirmed `--hdry` to acceptance. For native packaged acceptance pass `--exe /path/to/PumpViewer.app/Contents/MacOS/PumpViewer` to generate and verify a synthetic export through the frozen CLI. Run GUI cancellation, close, repeated export, video mutual exclusion and Unicode paths on the target Mac. Measure RSS and descriptor counts on representative models; no performance guarantee is implied by a synthetic smoke test. Stage intended files and run `python scripts/verify_public_release.py` before publication. All mandatory target dependencies and tests must execute; do not treat skipped tests as passed.

Optional local PMWIN profile: set `PV_PMWIN_PROFILE` to a JSON file outside the checkout. The file must contain `dis_sha256` and `bas_sha256` matching the actual input bytes; optional `hdry`, `steady_periods` (zero-based independently confirmed indices), `layer_type`, `section_target_layers`, and `section_checked_layers` express user-confirmed interpretation. No site-specific profile is distributed. Supply an explicit zone map for Zone Budget; zones are never inferred from project names or dimensions. The local profile is not scientific certification by the viewer.

For a confidential public-release audit, set `PV_PRIVATE_DENYLIST` to an external UTF-8 file containing one prohibited literal per line, then stage the intended files and run the public release verifier. Use object identifiers, paths, input fingerprints and distinctive private parameters; do not commit the denylist. A literal scan is not a substitute for reviewing binary media, generated results and Git history.
