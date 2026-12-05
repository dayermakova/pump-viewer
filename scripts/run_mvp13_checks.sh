#!/usr/bin/env bash
set -Eeuo pipefail
cd "$(dirname "$0")/.."
export QT_QPA_PLATFORM=${QT_QPA_PLATFORM:-offscreen}
export PV_MF6_EXE=${PV_MF6_EXE:-$(command -v mf6 || true)}
if [[ -z "$PV_MF6_EXE" || ! -x "$PV_MF6_EXE" ]]; then echo 'Set PV_MF6_EXE to an executable mf6'; exit 2; fi
WORK=${PV_MVP13_WORK:-$(mktemp -d "${TMPDIR:-/tmp}/pv-mvp13.XXXXXXXX")}
mkdir -p "$WORK"
printf 'MVP-13 evidence: %s\n' "$WORK"
exec > >(tee "$WORK/run.log") 2>&1
# Full MVP-12 export and targeted regression first; defer full pytest until the end.
PV_MVP12_WORK="$WORK/gis-check" PV_MVP12_SKIP_FULL=1 bash scripts/run_mvp12_checks.sh "$@"
python scripts/generate_mvp13_report_demos.py --output "$WORK/models" --mf6 "$PV_MF6_EXE"
D="$WORK/models"
python -m pump_viewer report --modflow "$D/twri/mfsim.nam" --observations "$D/twri/measurements.csv" --obs-output "$D/twri/twri.obs.csv" --zones "$D/twri/zones.npy" --totim 86400 --output "$WORK/twri.pdf"
python -m pump_viewer report --modflow "$D/transient/mfsim.nam" --observations "$D/transient/measurements.csv" --obs-output "$D/transient/transient.obs.csv" --zones "$D/transient/zones.npy" --baseline "$D/transient/baseline.npz" --totim 11 --section-row 6 --output "$WORK/transient.pdf"
A="$WORK/gis-check/transport-disv/a"
B="$WORK/gis-check/transport-disv/b"
python -m pump_viewer report --modflow "$B/mfsim.nam" --disv --baseline "$A/mfsim.nam" --zones "$B/zones.csv" --observations "$B/measurements.csv" --totim 1 --step 1 --section-line 0 .5 40 .5 --output "$WORK/disv.pdf"
python scripts/check_mvp13_reports.py "$WORK" | tee "$WORK/report-check.txt"
python -m pytest -q -rs tests/io/reports tests/ui/test_mvp13_gui.py | tee "$WORK/targeted.txt"
if [[ ${PV_MVP13_SKIP_FULL:-0} != 1 ]]; then
  python -m pytest -q -rs | tee "$WORK/pytest-full.txt"
fi
printf 'MVP-13 completed; evidence: %s\n' "$WORK"
