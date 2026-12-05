#!/usr/bin/env bash
set -euo pipefail
export PV_MF6_EXE="${PV_MF6_EXE:-$(command -v mf6)}"
test -x "$PV_MF6_EXE"
export QT_QPA_PLATFORM=${QT_QPA_PLATFORM:-offscreen}
WORK="$(mktemp -d "${TMPDIR:-/tmp}/pv-mvp07.XXXXXXXX")"
printf 'MVP-07 evidence: %s\n' "$WORK"
"$PV_MF6_EXE" -v
python scripts/generate_mf6_calibration_demos.py --output "$WORK/models" --mf6 "$PV_MF6_EXE" | tee "$WORK/generate.log"
for case in twri transient; do
  D="$WORK/models/$case"
  t=11; [[ "$case" != twri ]] || t=86400
  pump-viewer calibrate --modflow "$D/mfsim.nam" --observations "$D/measurements.csv" --obs-output "$D/$case.obs.csv" --totim "$t" --layer 1 --site well_a --export "$WORK/$case" | tee "$WORK/$case.log"
done
python - "$WORK" <<'PY'
import csv,json,math,sys
from pathlib import Path
root=Path(sys.argv[1])
for case,n in [('twri',4),('transient',44)]:
    d=root/case
    m=json.loads((d/'calibration.json').read_text()); s=m['statistics']
    assert s['n']==n and m['excluded']==0,m
    for k,v in [('me',0),('mae',.2),('rmse',math.sqrt(.05))]: assert math.isclose(s[k],v,abs_tol=1e-8),m
    rows=list(csv.DictReader((d/'pairs.csv').open())); assert len(rows)==n and all(r['status']=='ok' for r in rows)
    for kind in ('scatter','map','timeseries'): assert (d/f'{kind}.png').read_bytes().startswith(b'\x89PNG')
    print(case,s)
print('PASS: 6 PNG + 2 JSON + 2 CSV; known residuals and no excluded pairs')
PY
python -m pytest -q tests/io/observations/test_mvp07_calibration.py tests/ui/test_mvp07_gui.py -rs | tee "$WORK/pytest-calibration.log"
if [[ ${PV_MVP07_SKIP_FULL:-0} != 1 ]]; then python -m pytest -q -rs | tee "$WORK/pytest-full.log"; fi
printf 'All checks finished. Evidence: %s\n' "$WORK"
