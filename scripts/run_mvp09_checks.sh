#!/usr/bin/env bash
set -euo pipefail
export PV_MF6_EXE="${PV_MF6_EXE:-$(command -v mf6)}"
test -x "$PV_MF6_EXE"
export QT_QPA_PLATFORM=${QT_QPA_PLATFORM:-offscreen}
WORK="$(mktemp -d "${TMPDIR:-/tmp}/pv-mvp09.XXXXXXXX")"
printf 'MVP-09 evidence: %s\n' "$WORK"
"$PV_MF6_EXE" -v
python scripts/generate_mf6_disv_demo.py --output "$WORK/models" --mf6 "$PV_MF6_EXE" | tee "$WORK/generate.log"
A="$WORK/models/a/mfsim.nam"; B="$WORK/models/b/mfsim.nam"; R="$WORK/models/refined/mfsim.nam"
mkdir -p "$WORK/exports"
O="$WORK/exports"
three=(); if [[ "${PV_DISV_SKIP_3D:-0}" != 1 ]]; then three=(--export-3d "$O/head-3d.png"); else echo 'WARNING: 3D rendering explicitly skipped; not full graphical acceptance'; fi
pump-viewer disv --modflow "$A" --totim 1 --probe 10 .5 --export-map "$O/head.png" --section-line 0 .5 40 .5 --export-section "$O/section.png" ${three[@]+"${three[@]}"} | tee "$WORK/head.log"
pump-viewer disv --modflow "$A" --kind concentration --component solute --totim 1 --export-map "$O/concentration.png" | tee "$WORK/concentration.log"
pump-viewer disv --modflow "$B" --kind drawdown --baseline "$A" --totim 1 --export-map "$O/drawdown.png" | tee "$WORK/drawdown.log"
pump-viewer compare --disv --a "$A" --b "$B" --kind head --totim 1 --export-map "$O/delta-head.png" | tee "$WORK/delta-head.log"
pump-viewer compare --disv --a "$A" --b "$B" --kind concentration --component solute --totim 1 --export-map "$O/delta-concentration.png" | tee "$WORK/delta-concentration.log"
pump-viewer compare --disv --a "$A" --b "$B" --kind drawdown --baseline-a "$A" --baseline-b "$A" --totim 1 --export-map "$O/delta-drawdown.png" | tee "$WORK/delta-drawdown.log"
pump-viewer disv --modflow "$R" --totim 1 --layer 2 --export-map "$O/refined.png" | tee "$WORK/refined.log"
pump-viewer calibrate --disv --modflow "$A" --observations "$WORK/models/a/measurements.csv" --totim 1 --export "$O/calibration" | tee "$WORK/calibration.log"
for ext in npy csv; do
  pump-viewer zonebudget --disv --modflow "$A" --zones "$WORK/models/a/zones.$ext" --totim 1 --export "$O/zones-$ext" | tee "$WORK/zones-$ext.log"
done
python - "$O" "${PV_DISV_SKIP_3D:-0}" <<'PY'
import json,sys,math,csv
from pathlib import Path
p=Path(sys.argv[1]); skip=sys.argv[2]=='1'
def load(name): return json.loads((p/name).read_text())
def near(actual,expected): assert math.isclose(actual,expected,rel_tol=1e-7,abs_tol=1e-7),(actual,expected)
head=load('head.png.json'); near(head['probe']['value'],7.25); assert head['probe']['cell2d']==2; near(head['statistics_layer']['mean'],6.625)
section=load('section.png.json'); assert [i[2] for i in section['intervals']]==[1,2,3,4]; near(section['intervals'][-1][1],40.)
near(load('concentration.png.json')['statistics_layer']['mean'],7.)
near(load('drawdown.png.json')['statistics_layer']['min'],-3.)
d=load('delta-head.png.json'); near(d['statistics_layer']['mean'],1.625); near(d['statistics_layer']['rms'],math.sqrt(3.90625)); assert d['color_limits']==[-d['color_limits'][1],d['color_limits'][1]]
near(load('delta-concentration.png.json')['statistics_layer']['mean'],7.)
near(load('delta-drawdown.png.json')['statistics_layer']['mean'],-1.625)
r=load('refined.png.json'); assert r['shape']==[2,3] and r['statistics_all_layers']['count']==5 and r['statistics_layer']['count']==2; near(r['statistics_layer']['mean'],7.)
c=load('calibration/calibration.json'); assert c['excluded']==0 and c['statistics']['n']==4; near(c['statistics']['rmse'],math.sqrt(.05)); near(c['statistics']['mae'],.2)
z=load('zones-npy/zonebudget.json'); assert z==load('zones-csv/zonebudget.json'); assert len(z['transfers'])==1 and (z['transfers'][0]['from_zone'],z['transfers'][0]['to_zone'])==(1,2); near(z['transfers'][0]['rate'],1.)
for t in z['totals']: near(t['inflow'],1.); near(t['outflow'],1.); near(t['net'],0.)
images=list(p.rglob('*.png')); js=list(p.rglob('*.json')); cs=list(p.rglob('*.csv'))
assert len(images)==(13 if skip else 14) and len(js)==(11 if skip else 12) and len(cs)==7,(len(images),len(js),len(cs))
for f in images: assert f.read_bytes().startswith(b'\x89PNG'),f
for f in cs:
    with f.open() as stream: assert list(csv.DictReader(stream)),f
print(f'PASS: {len(images)} PNG + {len(js)} JSON + {len(cs)} CSV; analytic DISV head/GWT/zone/calibration, refinement and masking')
PY
python -m pytest -q tests/io/disv tests/ui/test_mvp09_gui.py -rs | tee "$WORK/pytest-disv.log"
if [[ ${PV_MVP09_SKIP_FULL:-0} != 1 ]]; then python -m pytest -q -rs | tee "$WORK/pytest-full.log"; fi
printf 'All checks finished. Evidence: %s\n' "$WORK"
