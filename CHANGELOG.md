# Changelog

## 1.0.0 — 2026-12-05

- Consolidates the 0.10.x visualization and engineering workflows.
- Structured-grid drawdown reference selector: STRT, saved steady-period state when supported, exact saved time, first saved state, or external reference.
- Revised loading-dialog lifecycle and public-source verifier.
- Published [macOS arm64 DMG](https://github.com/dayermakova/pump-viewer/releases/download/v1.0.0/PumpViewer-1.0.0-macos-arm64.dmg) for Apple Silicon / macOS 26+; ad-hoc signed, not notarized. The application source is pinned to [v1.0.0](https://github.com/dayermakova/pump-viewer/releases/tag/v1.0.0) (`eaa6e41`). New distributions require candidate-specific LIC-02 review.
- Fixed standalone budget export circular import.
- No new numerical algorithms or dependency upgrades in the version transition.

## 0.10.0-beta — source-only prerelease

- **MVP-17 / 17.1:** one-action PMWIN opening, latest saved TOTIM, first-saved relative drawdown, deferred CBC indexing and background fixed scales, observation and flux-cell workflows, automatic analysis previews, report context and Finder-safe FFmpeg lookup. Fixed startup routing and adapted existing tests. Known cosmetic issue: empty Opening model dialog may remain.
- **MVP-16.1:** restore full regression collection, preserve native Cocoa platform, handle solver signal permission failures, and distinguish Git policy skips in source archives.
- **MVP-16 / 15.1:** Bash 3.2 nounset-safe acceptance arrays, consolidated stage-by-stage acceptance and a single full regression run, native macOS arm64 candidate build and frozen import/window smoke. No release or notarization.
- **MVP-15 / 14.1:** model diagnostics for DIS/DISV/PMWIN (dry and no-flow markers, elevation screening, horizontal gradients, budget discrepancies, solver history), map/JSON and PDF sections. Correct multi-layer solver rerun verification by saved TOTIM.
- **MVP-14 / 13.1:** external MF6 or MODFLOW-2005 solver in an independent project copy, live log, convergence diagnostics, cancellation, fresh-result opening. Correct Qt field-growth enum and report path fields. No solver bundled.
- **MVP-13 / 12.1:** Matplotlib PDF reports, JSON provenance, head/drawdown maps and sections, head statistics, domain and zone budgets and calibration. Normalize FloPy structured CRS records; native same-CRS GeoJSON overlays without pyproj.
- **MVP-12:** DIS/DISV/PMWIN contours and GIS exports, optional CRS conversion, Shapefile and GeoTIFF. Paired PMWIN reader benchmark and RSS stage measurements.
- **MVP-11:** indexed mapped HDS/UCN and dense CBC layer reads, bounded result caches, cooperative background loading and cancellation, display-only 3D LOD, DISV spatial index; synthetic reader benchmarks up to one million cells.
- **MVP-10:** MODPATH 7 ASCII pathline, endpoint and timeseries import, sampled travel-time analysis, DIS/DISV overlays and exports. DISV scrollable laptop-screen layout.
- **MVP-09:** convex DISV polygon engine, matching GRB, map/section/3D wedges, saved GWF/GWT, point probe, scenario comparison, calibration and Zone Budget.
- **MVP-08:** saved-rate zone budgets for structured MF6 and basic classic CBC; directed transfers, table/chart GUI and CSV/PNG/JSON exports.
- **MVP-07:** independent measured versus calculated head calibration, residuals, ME/MAE/RMSE/NRMSE, scatter, residual maps and time series.
- **MVP-06:** matching-grid MF6 scenario differences (B minus A), head/drawdown/GWT, comparison GUI, symmetric map PNG and JSON statistics. Harden linked-window teardown with weak VTK observers and cancellable queued delivery.
- **MVP-05:** concentration map/3D/section PNG and JSON exports, direct concentration GUI startup at saved transport TOTIM, safe contour-label callbacks at QtInteractor shutdown.
- **MVP-04:** coupled GWF/GWT DIS import, concentration views and cell series.
- **MVP-01–03:** read calculated single GWF/DIS simulations via `mfsim.nam`, lazy saved heads, IDOMAIN masks, map/3D/sections, whole-model CBC via FloPy, explicit drawdown baseline, metric TWRI/transient demos, numerical comparisons and FloPy ATS template resolution (unsupported ATS rejected). Central version metadata and acceptance documentation.

### Historical 0.10.x acceptance

Reported final acceptance: Linux without GIS extras **735 passed / 27 skipped / 0 failed**, macOS **711 passed / 51 skipped / 0 failed**. Real mm4 PMWIN verification at TOTIM 180: layer 1 heads 149.21–160.60 m, DRN OUT 507.9385 m³/day, budget discrepancy −0.03%, 13 dry cells. Populated map observed at approximately 23 seconds on Mac, previously approximately 290 seconds to ready data; 1.1 GB CBC indexed on demand. These results are specific to the acceptance environment and model. All 13 GUI smoke windows and the local arm64 application build passed cycle 16.1 acceptance. At this historical stage prebuilt binary distribution was deferred pending LIC-02; local application builds were not notarized. See [release notes](RELEASE_NOTES_v0.10.0-beta.md).

## 0.9.0 beta

Initial public MIT source release; PMWIN and supported MODFLOW-2005/NWT result visualization. See [historical release notes](RELEASE_NOTES_0.9.0-beta.md).
