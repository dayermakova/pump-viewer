# Changelog

## 0.10.0 beta — local candidate (unpublished)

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

### Acceptance history

MVP-09–11 were accepted on the target stack, including real MP7 and million-cell benchmarks. MVP-12–14 fixes passed Linux and relevant native Mac targeted checks. Cycle 15 (reported): Linux without GIS **731 passed / 27 skipped**, with GIS **734 passed / 24 skipped**, no failures; exact MF6 rerun, real mm4 diagnostics and nine-page PDF. Mac GIS/PDF/Runner passed; Diagnostics targeted 12 passed / 2 skipped, but official script failed on an empty Bash array. MVP-15.1 fixes that script. Unified MVP-16 and the new native bundle are not yet accepted. See `MF6_MVP_16.md` for checks and limitations. Licence clearance for binary redistribution remains separate.

## 0.9.0 beta

Initial public MIT source release; PMWIN and supported MODFLOW-2005/NWT result visualization. See [historical release notes](RELEASE_NOTES_0.9.0-beta.md).
