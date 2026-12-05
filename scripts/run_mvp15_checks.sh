#!/usr/bin/env bash
set -Eeuo pipefail
cd "$(dirname "$0")/.."
export QT_QPA_PLATFORM=${QT_QPA_PLATFORM:-offscreen}
export PV_MF6_EXE=${PV_MF6_EXE:-$(command -v mf6 || true)}
export PV_MF2005_EXE=${PV_MF2005_EXE:-$(command -v mf2005 || true)}
WORK=$(mktemp -d "${TMPDIR:-/tmp}/pv-mvp15.XXXXXXXX")
printf 'MVP-15 evidence: %s\n' "$WORK"
exec > >(tee "$WORK/run.log") 2>&1
# Re-run the fixed verifier and all accepted previous checks before the new tests.
PV_MVP14_WORK="$WORK/previous" PV_MVP14_SKIP_FULL=1 bash scripts/run_mvp14_checks.sh "$@"
python build/make_ci_fixture.py --directory "$WORK/fixture"
PMWIN=$(python -c 'import json,sys; print(json.load(open(sys.argv[1]))["pmwin"])' "$WORK/fixture/fixture-info.json")
python -m pump_viewer diagnose --pmwin "$PMWIN" --totim 12 --output "$WORK/pmwin.json" --map "$WORK/pmwin.png"
checks=()
if [[ -n "$PV_MF6_EXE" && -x "$PV_MF6_EXE" ]]; then
  D="$WORK/previous/previous/gis-check/models"
  if [[ ! -d "$D/dis" ]]; then
    D="$WORK/analytic"
    python scripts/generate_mf6_gis_demo.py --output "$D" --mf6 "$PV_MF6_EXE"
  fi
  python -m pump_viewer diagnose --modflow "$D/dis/mfsim.nam" --gradient .09 --totim 1 --output "$WORK/dis.json" --map "$WORK/dis.png"
  python -m pump_viewer diagnose --modflow "$D/disv/mfsim.nam" --disv --gradient .09 --totim 1 --output "$WORK/disv.json" --map "$WORK/disv.png"
  R=$(python - "$WORK/previous/runs" <<'PY'
from pathlib import Path
import sys,json
p=list(Path(sys.argv[1]).glob('pv-run-*/run.json')); assert len(p)==1
print(json.loads(p[0].read_text())['model'])
PY
)
  python -m pump_viewer diagnose --modflow "$R" --totim 11 --output "$WORK/rerun.json" --map "$WORK/rerun.png"
  checks+=(--real)
else
  echo 'SKIP actual MF6 diagnostics: mf6 unavailable'
fi
if [[ $# -gt 0 ]]; then
  python -m pump_viewer diagnose --pmwin "$1" --totim 180 --output "$WORK/mm4.json" --map "$WORK/mm4.png"
  python -m pump_viewer report --pmwin "$1" --totim 180 --section-row 104 --output "$WORK/mm4-report.pdf" > "$WORK/mm4-report.log"
  checks+=(--mm4)
fi
python scripts/check_mvp15_diagnostics.py "$WORK" ${checks[@]+"${checks[@]}"} | tee "$WORK/diagnostics-check.txt"
python -m pytest -q -rs tests/io/diagnostics tests/ui/test_mvp15_gui.py | tee "$WORK/targeted.txt"
if [[ ${PV_MVP15_SKIP_FULL:-0} != 1 ]]; then python -m pytest -q -rs | tee "$WORK/pytest-full.txt"; fi
printf 'MVP-15 completed; evidence: %s\n' "$WORK"
