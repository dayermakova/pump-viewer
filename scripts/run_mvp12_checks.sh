#!/usr/bin/env bash
set -Eeuo pipefail
cd "$(dirname "$0")/.."
if [[ -n ${PV_MVP12_WORK:-} ]]; then
  WORK="$PV_MVP12_WORK"
  mkdir "$WORK"  # fail if it already exists
  WORK=$(cd "$WORK" && pwd)
else
  WORK=$(mktemp -d "${TMPDIR:-/tmp}/pv-mvp12.XXXXXXXX")
fi
export QT_QPA_PLATFORM=${QT_QPA_PLATFORM:-offscreen}
export PV_MF6_EXE=${PV_MF6_EXE:-$(command -v mf6 || true)}
if [[ -z "$PV_MF6_EXE" || ! -x "$PV_MF6_EXE" ]]; then echo 'MF6 solver not found: set PV_MF6_EXE'; exit 2; fi
printf 'Evidence: %s\n' "$WORK"
exec > >(tee "$WORK/run.log") 2>&1
python scripts/generate_mf6_gis_demo.py --output "$WORK/models" --mf6 "$PV_MF6_EXE"
python scripts/generate_mf6_gwt_demo.py --output "$WORK/plume" --mf6 "$PV_MF6_EXE"
python scripts/generate_mf6_disv_demo.py --output "$WORK/transport-disv" --mf6 "$PV_MF6_EXE"
python build/make_ci_fixture.py --directory "$WORK/pmwin"
PMWIN=$(python -c 'import json,sys; print(json.load(open(sys.argv[1]))["pmwin"])' "$WORK/pmwin/fixture-info.json")
python - "$PMWIN" <<'PY'
import json,sys
from pathlib import Path
(Path(sys.argv[1])/'pump_viewer_georef.json').write_text(json.dumps(dict(xoff=1000,yoff=2000,angrot=0,epsg=3763)))
PY
optional=()
if python -c 'import shapefile,pyproj,rasterio' >/dev/null 2>&1; then
  optional+=(--shapefile --geotiff --resolution 2)
elif [[ ${PV_MVP12_REQUIRE_GIS:-0} == 1 ]]; then
  echo 'Missing optional GIS dependencies; install .[gis]'; exit 2
else
  echo 'Optional GIS packages unavailable; native GeoJSON/PNG will be checked.'
fi
python -m pump_viewer gis-export --modflow "$WORK/models/dis/mfsim.nam" --totim 1 --step 1 --overlay "$WORK/models/dis/background.geojson" --export "$WORK/exports/dis" ${optional[@]+"${optional[@]}"}
python -m pump_viewer gis-export --modflow "$WORK/models/disv/mfsim.nam" --disv --totim 1 --step 1 --overlay "$WORK/models/disv/background.geojson" --export "$WORK/exports/disv"
python -m pump_viewer gis-export --modflow "$WORK/models/dis/mfsim.nam" --kind drawdown --baseline "$WORK/models/dis/baseline.npz" --totim 1 --levels 2 3 --export "$WORK/exports/drawdown"
python -m pump_viewer gis-export --modflow "$WORK/plume/mfsim.nam" --kind concentration --component solute --layer 1 --totim 100 --levels 10 20 30 --export "$WORK/exports/plume"
python -m pump_viewer gis-export --modflow "$WORK/transport-disv/a/mfsim.nam" --disv --kind concentration --component solute --totim 1 --levels 6 8 --export "$WORK/exports/disv-concentration"
python -m pump_viewer gis-export --modflow "$WORK/transport-disv/b/mfsim.nam" --disv --kind drawdown --baseline "$WORK/transport-disv/a/mfsim.nam" --totim 1 --levels -2 -1 --export "$WORK/exports/disv-drawdown"
python -m pump_viewer gis-export --pmwin "$PMWIN" --totim 12 --step 1 --export "$WORK/exports/pmwin"
python -m pump_viewer benchmark --pmwin "$PMWIN" --cache-mib 0 --output "$WORK/pmwin-benchmark.json"
python scripts/check_mvp12_exports.py "$WORK" | tee "$WORK/export-check.txt"
if [[ $# -gt 0 ]]; then
  python -m pump_viewer benchmark --pmwin "$1" --cache-mib 0 --output "$WORK/real-pmwin-benchmark.json"
fi
if [[ ${PV_MVP12_RSS:-0} == 1 ]]; then
  python -m pump_viewer benchmark --sizes 1000000 --steps 8 --cache-mib 32 --require-flopy --strict --output "$WORK/rss-flopy.json"
  python -m pump_viewer benchmark --sizes 1000000 --steps 8 --cache-mib 32 --without-flopy --strict --output "$WORK/rss-no-flopy.json"
fi
python -m pytest -q -rs tests/io/gis/test_mvp12_gis.py tests/ui/test_mvp12_gui.py | tee "$WORK/targeted.txt"
if [[ ${PV_MVP12_SKIP_FULL:-0} != 1 ]]; then
  python -m pytest -q -rs | tee "$WORK/pytest-full.txt"
fi
printf 'MVP-12 completed; evidence: %s\n' "$WORK"
