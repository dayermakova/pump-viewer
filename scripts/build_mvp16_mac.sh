#!/usr/bin/env bash
set -Eeuo pipefail
cd "$(dirname "$0")/.."
[[ $(uname -s) == Darwin && $(uname -m) == arm64 ]] || { echo 'Native macOS arm64 required'; exit 2; }
WORK=$(mktemp -d "${TMPDIR:-/tmp}/pv-mvp16-build.XXXXXXXX")
echo "Local build and evidence: $WORK"
python -m PyInstaller --noconfirm --clean --distpath "$WORK/dist" --workpath "$WORK/work" build/pump_viewer.spec
APP="$WORK/dist/PumpViewer.app"
codesign --force --sign - --timestamp=none "$APP"
codesign --verify --deep --strict --verbose=2 "$APP"
if [[ ${PV_BUILD_GIS:-0} == 1 ]]; then
  python scripts/verify_mvp16_app.py --app "$APP" --output "$WORK/verify" --require-gis
else
  python scripts/verify_mvp16_app.py --app "$APP" --output "$WORK/verify"
fi
printf 'APP=%s\n' "$APP"
