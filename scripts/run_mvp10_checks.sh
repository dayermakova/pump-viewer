#!/usr/bin/env bash
set -euo pipefail
export QT_QPA_PLATFORM=${QT_QPA_PLATFORM:-offscreen}
WORK="$(mktemp -d "${TMPDIR:-/tmp}/pv-mvp10.XXXXXXXX")"
printf 'MVP-10 evidence: %s\n' "$WORK"
MF="${PV_MF6_EXE:-$(command -v mf6 || true)}"
MP="${PV_MP7_EXE:-$(command -v mp7 || command -v mpath7 || true)}"
opts=(--synthetic-only)
if [[ -n "$MP" && -n "$MF" ]]; then
  test -x "$MP"; test -x "$MF"; opts=(--mp7 "$MP" --mf6 "$MF")
fi
python scripts/generate_mf6_modpath_demo.py --output "$WORK/models" ${opts[@]+"${opts[@]}"} | tee "$WORK/generate.log"
D="$WORK/models/synthetic"
args=(--pathline "$D/demo.mppth" --endpoint "$D/demo.mpend" --timeseries "$D/demo.timeseries" --well-node 4 --groups 1 --isochrones 5 10 20 --time-unit days)
pump-viewer modpath ${args[@]+"${args[@]}"} --export "$WORK/pathline" | tee "$WORK/pathline.log"
pump-viewer modpath ${args[@]+"${args[@]}"} --source timeseries --export "$WORK/timeseries" | tee "$WORK/timeseries.log"
python - "$WORK" <<'PY'
import json,csv,sys
from pathlib import Path
p=Path(sys.argv[1])
for name in ('pathline','timeseries'):
    d=p/name; r=json.loads((d/'modpath.json').read_text()); assert r['particles']==2 and r['points']==6 and r['groups']==[1]; assert r['travel_time']==dict(min=10,max=20,mean=15); assert r['isochrone_counts']=={'5.0':2,'10.0':2,'20.0':1}; assert r['sampled_capture_cells']==[dict(node=1,particles=2,min_time=10,max_time=20,mean_time=15)]
    for f in ('map.png','3d.png'): assert (d/f).read_bytes().startswith(b'\x89PNG')
    for f,n in [('tracks.csv',6),('endpoints.csv',2),('isochrones.csv',5),('capture_cells.csv',1)]:
        with (d/f).open() as s: assert len(list(csv.DictReader(s)))==n
print('PASS: 4 PNG + 2 JSON + 8 CSV; 2 selected particles; min/mean/max 10/15/20 days; 5 isochrone markers per source')
PY
if [[ -n "$MF" ]]; then
  export PV_MF6_EXE="$MF"
  python scripts/generate_mf6_zonebudget_demo.py --output "$WORK/models/dis" --mf6 "$MF" | tee "$WORK/dis.log"
  python scripts/generate_mf6_disv_demo.py --output "$WORK/models/disv" --mf6 "$MF" | tee "$WORK/disv.log"
  pump-viewer modpath ${args[@]+"${args[@]}"} --modflow "$WORK/models/dis/mfsim.nam" --export "$WORK/dis-overlay" | tee "$WORK/dis-overlay.log"
  pump-viewer modpath ${args[@]+"${args[@]}"} --modflow "$WORK/models/disv/a/mfsim.nam" --export "$WORK/disv-overlay" | tee "$WORK/disv-overlay.log"
  python - "$WORK" <<'PY'
import json,sys
from pathlib import Path
p=Path(sys.argv[1]); assert json.loads((p/'dis-overlay/modpath.json').read_text())['grid_overlay']=='structured'; assert json.loads((p/'disv-overlay/modpath.json').read_text())['grid_overlay']=='vertex'; print('PASS: DIS and DISV overlay exports')
PY
else
  echo 'SKIP: MF6 executable missing, DIS/DISV overlays not verified'
fi
if [[ -n "$MP" && -n "$MF" ]]; then
  R="$WORK/models/real"
  pump-viewer modpath --pathline "$R/tracking.mppth" --endpoint "$R/tracking.mpend" --modflow "$R/mfsim.nam" --well-node 4 --time-unit days --export "$WORK/real-pathline" | tee "$WORK/real-pathline.log"
  pump-viewer modpath --timeseries "$R/tracking.timeseries" --endpoint "$R/tracking.mpend" --modflow "$R/mfsim.nam" --well-node 4 --time-unit days --export "$WORK/real-timeseries" | tee "$WORK/real-timeseries.log"
  python - "$WORK" <<'PY'
import json,sys
from pathlib import Path
p=Path(sys.argv[1]); a=json.loads((p/'real-pathline/modpath.json').read_text()); b=json.loads((p/'real-timeseries/modpath.json').read_text()); assert a['tracks']>0 and b['tracks']>0 and a['endpoint_count']==b['endpoint_count']>0; print('PASS: real MP7 outputs parsed')
PY
else
  echo 'SKIP: mp7 or mf6 unavailable; synthetic-format acceptance only'
fi
python -m pytest -q tests/io/modpath tests/ui/test_mvp09_gui.py tests/ui/test_mvp10_gui.py -rs | tee "$WORK/pytest-mvp10.log"
if [[ ${PV_MVP10_SKIP_FULL:-0} != 1 ]]; then python -m pytest -q -rs | tee "$WORK/pytest-full.log"; fi
printf 'All checks finished. Evidence: %s\n' "$WORK"
