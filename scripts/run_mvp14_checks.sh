#!/usr/bin/env bash
set -Eeuo pipefail
cd "$(dirname "$0")/.."
export QT_QPA_PLATFORM=${QT_QPA_PLATFORM:-offscreen}
export PV_MF6_EXE=${PV_MF6_EXE:-$(command -v mf6 || true)}
export PV_MF2005_EXE=${PV_MF2005_EXE:-$(command -v mf2005 || true)}
if [[ -n ${PV_MVP14_WORK:-} ]]; then
  WORK="$PV_MVP14_WORK"
  mkdir "$WORK"
  WORK=$(cd "$WORK" && pwd)
else
  WORK=$(mktemp -d "${TMPDIR:-/tmp}/pv-mvp14.XXXXXXXX")
fi
printf 'MVP-14 evidence: %s\n' "$WORK"
exec > >(tee "$WORK/run.log") 2>&1
if [[ -n "$PV_MF6_EXE" && -x "$PV_MF6_EXE" ]]; then
  if [[ ${PV_MVP14_SKIP_PREVIOUS:-0} != 1 ]]; then
    PV_MVP13_WORK="$WORK/previous" PV_MVP13_SKIP_FULL=1 bash scripts/run_mvp13_checks.sh "$@"
    D="$WORK/previous/models"
  else
    D="$WORK/models"
    python scripts/generate_mf6_demos.py --output "$D" --mf6 "$PV_MF6_EXE"
  fi
  python scripts/check_mvp14_run.py --source "$D/transient" --work-root "$WORK/runs" --mf6 "$PV_MF6_EXE" | tee "$WORK/runner-check.txt"
else
  echo 'SKIP real MF6 runs: mf6 not installed; checking GUI and synthetic runner tests'
  unset PV_MF6_EXE
  python -m pytest -q -rs tests/io/gis/test_mvp12_gis.py tests/ui/test_mvp12_gui.py tests/io/reports tests/ui/test_mvp13_gui.py | tee "$WORK/previous-targeted.txt"
fi
if [[ -z "$PV_MF2005_EXE" ]]; then echo 'SKIP real MF2005 solver test (not installed)'; unset PV_MF2005_EXE; fi
python -m pytest -q -rs tests/io/runner tests/ui/test_mvp14_gui.py | tee "$WORK/targeted.txt"
if [[ ${PV_MVP14_SKIP_FULL:-0} != 1 ]]; then python -m pytest -q -rs | tee "$WORK/pytest-full.txt"; fi
printf 'MVP-14 completed; evidence: %s\n' "$WORK"
