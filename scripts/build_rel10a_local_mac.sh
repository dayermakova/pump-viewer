#!/usr/bin/env bash
# LOCAL validation only. The official build/build.py LIC-02 gate stays intact.
set -Eeuo pipefail
cd "$(dirname "$0")/.."
[[ $(uname -s) == Darwin && $(uname -m) == arm64 ]] || { echo 'Native macOS arm64 required'; exit 2; }
PYTHON=${PYTHON:-python}
# Historical REL-1.0-A script: never mislabel a stable executable as beta.
"$PYTHON" -c 'from pathlib import Path; import sys; sys.path.insert(0,"build"); import rc_tools; sys.exit(0 if rc_tools.version()=="0.10.0" and rc_tools.release_channel()=="beta" else 1)' || { echo 'Historical 0.10.x build only; use scripts/release_100.py for 1.0.0'; exit 2; }
WORK=$(mktemp -d "${TMPDIR:-/tmp}/pv-rel10a-local.XXXXXXXX")
echo "LOCAL ONLY — NOT FOR DISTRIBUTION. LIC-02 remains pending."
echo "WORK=$WORK"
"$PYTHON" - <<'PY'
import sys, platform, importlib.metadata as md
if sys.version_info[:2] != (3, 13) or platform.machine() != 'arm64':
    raise SystemExit('Use the native arm64 Python 3.13 build environment.')
expected = {'PyInstaller':'6.16.0', 'PySide6':'6.12.0', 'pyvista':'0.49.2',
            'vtk':'9.7.2', 'numpy':'2.5.5', 'flopy':'3.12.0',
            'matplotlib':'3.11.2', 'pyvistaqt':'0.14.1'}
for package, wanted in expected.items():
    actual = md.version(package)
    if actual != wanted:
        raise SystemExit(f'{package}: expected {wanted}, got {actual}; use the existing pinned environment.')
print('Pinned stack: OK')
PY
"$PYTHON" -m pip freeze > "$WORK/build-environment.txt"
"$PYTHON" -m PyInstaller --noconfirm --clean \
  --distpath "$WORK/dist" --workpath "$WORK/work" build/pump_viewer.spec \
  2>&1 | tee "$WORK/pyinstaller.log"
APP="$WORK/dist/PumpViewer.app"
EXE="$APP/Contents/MacOS/PumpViewer"
[[ -f "$EXE" ]] || { echo 'Missing bundled executable'; exit 1; }
[[ $(lipo -archs "$EXE") == arm64 ]] || { echo 'Unexpected executable architecture'; exit 1; }
# Use existing path exclusions; this is not a full native/component licence audit.
"$PYTHON" build/rc_tools.py "$APP" > "$WORK/content-audit.json"
# Finalize ALL internal resources before the final ad-hoc seal. Record local
# build provenance, not a false LIC-02 approval or an inventory of the bundle.
"$PYTHON" - "$APP" "$WORK" <<'PY'
import datetime, hashlib, importlib.metadata as md, json, os, platform, subprocess, sys
from pathlib import Path
sys.path.insert(0, str(Path('build').resolve()))
import rc_tools
app, work = map(Path, sys.argv[1:])
try:
    revision = subprocess.check_output(['git', 'rev-parse', 'HEAD'], stderr=subprocess.DEVNULL, text=True).strip()
    dirty = bool(subprocess.check_output(['git', 'status', '--porcelain', '--untracked-files=normal']))
except (OSError, subprocess.CalledProcessError):
    revision, dirty = None, None
names = ('PyInstaller','PySide6','PySide6_Essentials','PySide6_Addons','shiboken6','numpy','pyvista','pyvistaqt','vtk','flopy','matplotlib','Pillow','pyshp','pyproj','rasterio')
versions = {}
for name in names:
    try: versions[name] = md.version(name)
    except md.PackageNotFoundError: versions[name] = None
manifest = {
    'product': 'Pump Viewer', 'version': rc_tools.version(),
    'release_channel': rc_tools.release_channel(), 'candidate': 'REL-1.0-A local',
    'base_commit': '47b9f9d8afca493c902726971d8f2d1a9f0ded28',
    'checkout_commit': revision, 'worktree_dirty': dirty,
    'created_utc': datetime.datetime.now(datetime.timezone.utc).isoformat(),
    'platform': platform.platform(), 'architecture': platform.machine(),
    'python': sys.version.split()[0], 'build_environment_packages': versions,
    'gis_build_requested': os.environ.get('PV_BUILD_GIS', '0') == '1',
    'bundle_identifier': rc_tools.macos_bundle_identifier(app),
    'minimum_macos': rc_tools.macos_bundle_minimum(app),
    'signing': 'ad-hoc planned', 'notarization': 'none',
    'distribution': 'LOCAL VALIDATION ONLY — DO NOT DISTRIBUTE',
    'lic02': {'status': 'REVIEW_PENDING', 'binary_redistribution': False},
    'ffmpeg_bundled': False,
    'inventory_note': 'Build-environment versions are not proof of embedded components or source correspondence.',
}
text = json.dumps(manifest, indent=2, ensure_ascii=False) + '\n'
(app/'Contents/Resources/build-manifest.json').write_text(text, encoding='utf-8')
(work/'build-manifest-before-seal.json').write_text(text, encoding='utf-8')
PY
codesign --force --sign - --timestamp=none "$APP"
codesign --verify --deep --strict --verbose=2 "$APP" 2>&1 | tee "$WORK/codesign-verify.log"
codesign -dv --verbose=4 "$APP" 2>&1 | tee "$WORK/codesign-details.log"
grep -q '^Signature=adhoc' "$WORK/codesign-details.log" || { echo 'Expected ad-hoc signature'; exit 1; }
# Nothing writes inside APP after sealing. Stage the complete bundle with ditto
# (preserve framework links); the DMG contains the .app, not its loose contents.
STAGE="$WORK/image-root"
mkdir -p "$STAGE"
ditto "$APP" "$STAGE/PumpViewer.app"
codesign --verify --deep --strict "$STAGE/PumpViewer.app"
DMG="$WORK/dist/PumpViewer-0.10.0-beta-REL10A-LOCAL-ONLY-arm64.dmg"
hdiutil create -volname 'Pump Viewer LOCAL ONLY' -srcfolder "$STAGE" -format UDZO "$DMG"
hdiutil verify "$DMG"
MOUNT="$WORK/mounted"
mkdir -p "$MOUNT"
attached=0
cleanup() {
  if [[ $attached == 1 ]]; then hdiutil detach "$MOUNT" >/dev/null || true; fi
}
trap cleanup EXIT
hdiutil attach -nobrowse -readonly -mountpoint "$MOUNT" "$DMG"
attached=1
codesign --verify --deep --strict "$MOUNT/PumpViewer.app"
cmp "$APP/Contents/Resources/build-manifest.json" "$MOUNT/PumpViewer.app/Contents/Resources/build-manifest.json"
hdiutil detach "$MOUNT"
attached=0
# Outcome and DMG hash are external; do not invalidate the seal.
"$PYTHON" - "$WORK" "$DMG" <<'PY'
import hashlib, json, sys
from pathlib import Path
work, dmg = map(Path, sys.argv[1:])
with dmg.open('rb') as f: digest = hashlib.file_digest(f, 'sha256').hexdigest()
manifest = json.loads((work/'build-manifest-before-seal.json').read_text(encoding='utf-8'))
manifest['signing'] = 'ad-hoc verified on original, staged and mounted app'
manifest['artifact'] = {'name': dmg.name, 'size_bytes': dmg.stat().st_size, 'sha256': digest}
manifest['dmg_verification'] = 'hdiutil verify and mounted bundle codesign: PASS'
(work/'build-manifest.json').write_text(json.dumps(manifest, indent=2, ensure_ascii=False)+'\n', encoding='utf-8')
(work/'SHA256SUMS.txt').write_text(f'{digest}  {dmg.relative_to(work).as_posix()}\n', encoding='ascii')
PY
printf '\nLOCAL ONLY — LIC-02 NOT APPROVED.\nAPP=%s\nDMG=%s\nEVIDENCE=%s\n' "$APP" "$DMG" "$WORK"
