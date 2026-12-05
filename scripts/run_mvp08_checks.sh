#!/usr/bin/env bash
set -euo pipefail
export PV_MF6_EXE="${PV_MF6_EXE:-$(command -v mf6)}"
test -x "$PV_MF6_EXE"
export QT_QPA_PLATFORM=${QT_QPA_PLATFORM:-offscreen}
WORK="$(mktemp -d "${TMPDIR:-/tmp}/pv-mvp08.XXXXXXXX")"
printf 'MVP-08 evidence: %s\n' "$WORK"
"$PV_MF6_EXE" -v
python scripts/generate_mf6_zonebudget_demo.py --output "$WORK/model" --mf6 "$PV_MF6_EXE" | tee "$WORK/generate.log"
for ext in npy csv; do
  pump-viewer zonebudget --modflow "$WORK/model/mfsim.nam" --zones "$WORK/model/zones.$ext" --totim 1 --export "$WORK/$ext" | tee "$WORK/$ext.log"
done
python - "$WORK" <<'PY'
import json,sys,math,csv
from pathlib import Path
p=Path(sys.argv[1]); a=json.loads((p/'npy/zonebudget.json').read_text()); b=json.loads((p/'csv/zonebudget.json').read_text()); assert a==b
assert len(a['transfers'])==1 and (a['transfers'][0]['from_zone'],a['transfers'][0]['to_zone'])==(1,2)
assert math.isclose(a['transfers'][0]['rate'],1,abs_tol=1e-7)
assert len(a['totals'])==2
for t in a['totals']:
    assert math.isclose(t['inflow'],1,abs_tol=1e-7) and math.isclose(t['outflow'],1,abs_tol=1e-7) and abs(t['net'])<1e-7,t
for ext in ('npy','csv'):
    assert (p/ext/'zonebudget.png').read_bytes().startswith(b'\x89PNG')
    for name in ('components','transfers','totals'): assert list(csv.DictReader((p/ext/f'{name}.csv').open()))
print('PASS: 2 PNG + 2 JSON + 6 CSV; zone 1 -> 2 = 1 m3/day; both zones close')
PY
python -m pytest -q tests/io/budget/test_mvp08_zonebudget.py tests/ui/test_mvp08_gui.py -rs | tee "$WORK/pytest-zonebudget.log"
if [[ ${PV_MVP08_SKIP_FULL:-0} != 1 ]]; then python -m pytest -q -rs | tee "$WORK/pytest-full.log"; fi
printf 'All checks finished. Evidence: %s\n' "$WORK"
