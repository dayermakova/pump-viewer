# Changelog

## 0.10.0 beta — local candidate

- MVP-09 candidate: native DISV polygon engine, matching GRB, map/section/3D wedges, saved GWF/GWT, point probe, scenario comparison, calibration and Zone Budget. Analytic and local-refinement demos; real solver and GUI acceptance pending.
- MVP-08 accepted (reported): 583 passed / 23 skipped; zonal transfer 1 m³/day, closed zones, PMWIN fixture and Mac GUI passed.

- MVP-08 candidate: saved-rate zone budgets for structured MF6 and basic classic CBC, directed transfers, table/chart GUI, CSV/PNG/JSON exports, analytic benchmark. Subsequently accepted on the target stack.
- MVP-07 accepted (reported): measured vs calculated head calibration, 565 passed / 23 skipped, synthetic RMSE 0.223607 m.
- MVP-06 accepted (reported): two full runs 553 passed / 23 skipped and Mac comparison GUI.

- MVP-06: cellwise MF6 scenario differences (B minus A), head/drawdown/GWT, independent comparison GUI, symmetric map PNG and JSON statistics, paired synthetic benchmarks. Hardened linked-window teardown with weak VTK observers and cancellable queued delivery; subsequently accepted on the target stack.
- MVP-05 reported acceptance: 41 MF6, 12 MT3DMS, six concentration PNG/JSON exports and direct Mac concentration GUI passed; full run 536 passed, 23 skipped, one linked-window release failure.

- MVP-05 local candidate: CLI concentration map/3D/section PNG and JSON exports, direct concentration GUI startup at saved transport TOTIM, and safer contour-label callbacks during QtInteractor shutdown.
- MVP-04: coupled GWF/GWT DIS import, concentration views and cell series. Linux acceptance reported: plume solved normally; 28 MF6 tests and 12 MT3DMS tests passed; the remaining GUI regression and missing export/startup paths are addressed by MVP-05, pending full acceptance.

- Read calculated MODFLOW 6 single GWF/DIS simulations via `mfsim.nam`, with lazy saved heads, time steps, IDOMAIN masking, maps, 3D and sections.
- Whole-model saved CBC budget via FloPy; explicit baseline for drawdown.
- Metric TWRI and transient demo generators; numerical solver comparison tests.
- FloPy 3.12 ATS template resolution; reject unsupported ATS and malformed output names; serialize CBC reads and close; reject missing CBC records.
- Updated version metadata and acceptance documentation. macOS candidate not yet validated or published.

## 0.9.0 beta

Initial public MIT source release; PMWIN and supported MODFLOW-2005/NWT result visualization. See [historical release notes](RELEASE_NOTES_0.9.0-beta.md).

### Local MVP-10 (0.10.0 beta)

- MODPATH 7 ASCII pathline / endpoint / timeseries viewer and sampled travel-time analysis.
- Optional DIS/DISV plan-grid overlays and export.
- DISV viewer: scrollable controls and resizable map canvas for laptop screens.

### MVP-11 (local development)

- Indexed memory-mapped HDS/UCN and dense CBC layer reads; bounded numerical caches.
- Cooperative background loading and cancellation, display-only 3D sampling, DISV spatial indexing.
- Synthetic reader and spatial-index benchmarks; see MF6_MVP_11.md for scope and acceptance thresholds.
