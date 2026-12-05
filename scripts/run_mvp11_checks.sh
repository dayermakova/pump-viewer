#!/usr/bin/env bash
set -uo pipefail
cd "$(dirname "$0")/.." || exit 1
WORK=$(mktemp -d "${TMPDIR:-/tmp}/pv-mvp11.XXXXXXXX") || exit 1
export QT_QPA_PLATFORM=${QT_QPA_PLATFORM:-offscreen}
export PV_MF6_EXE=${PV_MF6_EXE:-$(command -v mf6 || true)}
status=0
flags=(); if [[ ${PV_MVP11_STRICT_BENCH:-1} == 1 ]]; then flags+=(--strict); fi
printf 'Evidence: %s\n' "$WORK"
python -m pump_viewer benchmark --sizes 100000 1000000 --steps 8 --cache-mib 32 --require-flopy ${flags[@]+"${flags[@]}"} --output "$WORK/benchmark.json" 2>&1 | tee "$WORK/benchmark.log" || status=1
python -m pytest -q -rs tests/io/modflow/test_mvp11_large.py tests/ui/test_mvp11_gui.py tests/ui/test_mvp09_gui.py 2>&1 | tee "$WORK/targeted.txt" || status=1
if [[ ${PV_MVP11_SKIP_FULL:-0} != 1 ]]; then python -m pytest -q -rs 2>&1 | tee "$WORK/pytest-full.txt" || status=1; fi
printf 'MVP-11 exit=%s; evidence: %s\n' "$status" "$WORK"
exit "$status"
