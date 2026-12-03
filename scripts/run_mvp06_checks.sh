#!/usr/bin/env bash
# Run from repository root with the established Python/MF6 environment active.
set -euo pipefail
export PV_MF6_EXE="${PV_MF6_EXE:-$(command -v mf6)}"
test -x "$PV_MF6_EXE"
export QT_QPA_PLATFORM=${QT_QPA_PLATFORM:-offscreen}
WORK="$(mktemp -d "${TMPDIR:-/tmp}/pv-mvp06.XXXXXXXX")"
D="$WORK/models"
OUT="$WORK/maps"
mkdir -p "$OUT"
printf 'MVP-06 evidence: %s\n' "$WORK"
"$PV_MF6_EXE" -v
python scripts/generate_mf6_comparison_demos.py --output "$D" --mf6 "$PV_MF6_EXE" | tee "$WORK/generate.log"
pump-viewer compare --a "$D/transient-a/mfsim.nam" --b "$D/transient-b/mfsim.nam" --kind head --totim 11 --layer 1 --export-map "$OUT/head.png" | tee "$WORK/head.log"
pump-viewer compare --a "$D/transient-a/mfsim.nam" --b "$D/transient-b/mfsim.nam" --kind drawdown --baseline-a "$D/transient-a/baseline.npz" --baseline-b "$D/transient-b/baseline.npz" --totim 11 --layer 1 --export-map "$OUT/drawdown.png" | tee "$WORK/drawdown.log"
pump-viewer compare --a "$D/plume-a/mfsim.nam" --b "$D/plume-b/mfsim.nam" --kind concentration --component solute --totim 100 --layer 1 --export-map "$OUT/concentration.png" | tee "$WORK/concentration.log"
python - "$OUT" <<'PY'
import json, sys, math
from pathlib import Path
out=Path(sys.argv[1])
for kind,t,count in [('head',11,119),('drawdown',11,119),('concentration',100,199)]:
    p=out/f'{kind}.png'
    assert p.read_bytes().startswith(b'\x89PNG') and p.stat().st_size>1000, p
    m=json.loads(Path(str(p)+'.json').read_text()); s=m['statistics_layer']; lo,hi=m['color_limits']
    assert m['quantity']==kind and m['totim']==t and m['convention']=='B - A'
    assert s['count']==count and m['excluded_layer']==1, m
    assert lo==-hi and hi>0 and s['rms']>0 and all(math.isfinite(s[k]) for k in ('min','max','mean','rms')), m
    assert (s['mean']<0 if kind=='head' else s['mean']>0), m
    print(kind,s)
print('PASS: three comparison PNGs + three JSONs, masks, sign and zero-centered scales')
PY
python -m pytest -q tests/io/mf6 -rs | tee "$WORK/pytest-mf6.log"
python -m pytest -q tests/ui/test_mvp06_gui.py tests/ui/test_v1_stage4.py::test_closed_concentration_window_is_released -rs | tee "$WORK/pytest-gui.log"
if [[ ${PV_MVP06_SKIP_FULL:-0} != 1 ]]; then python -m pytest -q -rs | tee "$WORK/pytest-full.log"; fi
printf 'All checks finished. Evidence: %s\n' "$WORK"
