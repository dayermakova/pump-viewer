# MVP-12 — contours, GIS and paired PMWIN benchmark

Local development only. Base: public 9dbe192 plus MVP-01–11 (target e28c53f). Version remains 0.10.0 beta. MVP-11 acceptance reported by user: 651 passed, 23 skipped, 0 failed.

## Install and acceptance

```sh
unzip -o ~/Downloads/PumpViewer_MF6-MVP-12.zip -d .
python -m pip install -e '.[test]' --no-deps
# Optional, for full GIS acceptance:
python -m pip install 'pyshp>=2.3' 'pyproj>=3.6' 'rasterio>=1.4'
export PV_MF6_EXE="$(command -v mf6)"
git diff --check
PV_MVP12_REQUIRE_GIS=1 bash scripts/run_mvp12_checks.sh
```
Without optional packages omit the PV_MVP12_REQUIRE_GIS flag. Pass an absolute real PMWIN project directory as the first positional argument to the script to include it in acceptance. Set PV_MVP12_RSS=1 to also run paired synthetic RSS benchmarks. No publishing commands.

Expected: 7 PNG, 7 JSON map metadata, 14 GeoJSON files; optional shapefile sidecars and GeoTIFF. Analytical head rows 8,7,6,5 m; levels 6 and 7 at local x=25 and 15 m, length 20 m each. Georeference origin (1000,2000), 30 degrees, EPSG:3763. Three background features. Drawdown from baseline 9 m: 1,2,3,4 m. PMWIN fixture: 5 valid cells, 1 head frame and 2 CBC times. All compared arrays must match exactly. Full suite target 683 passed / 23 skipped / 0 failed with optional GIS dependencies; without all three optional packages, 680 / 26 / 0. These are targets, not verified full-suite results.

## Real PMWIN benchmark

```sh
pump-viewer benchmark --pmwin "$PROJECT" --cache-mib 0 --output pmwin-benchmark.json
pump-viewer benchmark --pmwin "$PROJECT" --cache-mib 32 --output pmwin-cached.json
pump-viewer benchmark --sizes 1000000 --steps 8 --cache-mib 32 --require-flopy --strict --output rss-flopy.json
pump-viewer benchmark --sizes 1000000 --steps 8 --cache-mib 32 --without-flopy --strict --output rss-no-flopy.json
```
The paired reader benchmark compares old seek/read + stack versus current mmap with a shared record index; the old reader was not an eager all-times loader. HDS frames and classic CBC terms/layers are checked, not just checksums. `--heads`, `--budget`, `--shape NLAY NROW NCOL` allow explicit files; `--layer` selects timing layer, `--max-states` limits sampled states, `--cbc-layer-only` limits CBC comparison. Default checks all states and layers. Timing is informational, mismatch is an error. RSS stages distinguish import and reads; high-water RSS is not a cache size. Compare both synthetic invocations on both platforms before attributing the difference to OS or FloPy.

## GIS commands

Let W be the evidence directory printed by the acceptance script.

```sh
pump-viewer contours --modflow "$W/models/dis/mfsim.nam" --totim 1 --step 1 --overlay "$W/models/dis/background.geojson" --export /tmp/contours
pump-viewer gis-export --modflow "$W/models/disv/mfsim.nam" --disv --totim 1 --levels 6 7 --shapefile --geotiff --resolution 2 --export /tmp/gis
pump-viewer contours --modflow "$W/models/dis/mfsim.nam" --totim 1 --gui
```
Use `--kind head|drawdown|concentration`, `--component` for concentration, explicit `--baseline` for drawdown (and `--baseline-time` for DISV). `--layer` is one-based. Omit step/levels for automatic levels. `--no-labels` disables labels. `--overlay` repeatable; untagged GeoJSON assumed WGS84 unless `--overlay-native` explicitly asserts model coordinates. For PMWIN, put `pump_viewer_georef.json` in project directory or supply `--georef` with actual parameters: `{"xoff":1000,"yoff":2000,"angrot":30,"epsg":3763}` is an example, not a recommended site CRS. MF6 reads native origin, rotation and CRS where provided. `--crs` assigns missing CRS. No silent CRS assignment.

Native-coordinate GeoJSON uses a legacy CRS extension for known projected coordinates and is not RFC 7946 when projected/local. Use `--wgs84` with pyproj for geographic GeoJSON. GeoTIFF requires known projected metre CRS and explicit resolution; pixel-centre cell sampling, no raster interpolation. Shapefile requires pyshp, CRS sidecar requires pyproj. Optional dependencies must be included and verified in any future frozen application. Unknown CRS is reported; local maps still work.

Contours are approximations using valid-cell triangle fans and bounded vertex reconstruction; no bridging inactive cells, no extrapolation outside the domain. DISV support remains limited to convex polygons. Full-layer GIS operations are not covered by the million-cell reader benchmark. The separate Contours / GIS window avoids changing existing map renderers. No calibration or model outputs are modified.

## Validation scope

Local environment lacks FloPy, solver, PySide6 and PyVista. Numerical, synthetic and optional GIS tests run locally; actual MF6 generation and GUI require acceptance on the target stack. No full-suite or frozen-app pass claimed.

### MVP-12.1 correction

FloPy 3.12 may return CRS as a one-row structured recarray with tag `crs`
and value `EPSG:3763`. Extract the value rather than stringifying the tuple.
Same-CRS native GeoJSON overlays do not import pyproj. Different CRS still
requires reprojection with pyproj; never relabel coordinates as a substitute.
The GIS dialog uses wrapped labels, full path tooltips and scrollable options;
missing optional output dependencies disable their controls. The normal
MVP-12 runner retains its original full-suite check; MVP-13 can defer that
check to avoid running the full suite twice.
