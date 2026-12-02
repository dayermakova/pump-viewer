# MF6-MVP-03 — local acceptance of 0.10.0 beta

Apply to the root of the repository **after MVP-01 and MVP-02**. No publishing,
no tags, no push. Version 0.10.0 with the existing beta channel retained.
The old 0.9.0 release notes and owner decisions remain historical records.

## Linux: test and transfer the demos

In the existing Python 3.13.5 environment:

```bash
unzip -o "$HOME/Downloads/PumpViewer_MF6-MVP-03.zip" -d .
python -m pip install -e '.[test]' --no-deps
export PV_MF6_EXE="$(command -v mf6)"
"$PV_MF6_EXE" -v
DEMO="$(pwd)/../mf6-demo"
# Set DEMO to the actual existing solved cycle-2 directory if different.
python scripts/check_mf6_demo.py "$DEMO/twri/mfsim.nam"
python scripts/check_mf6_demo.py "$DEMO/transient/mfsim.nam"
QT_QPA_PLATFORM=offscreen python -m pytest -q tests/io/mf6 -rs
QT_QPA_PLATFORM=offscreen python -m pytest -q -rs
```

Expected with the same environment: 19 MF6 tests pass (no skips); full suite
513 passed, 23 skipped, 0 failed. Counts are predictions, not a new full test result.
If regenerating, use `python scripts/generate_mf6_demos.py --output /tmp/pv-mf6-010 --mf6 "$PV_MF6_EXE"`
and set DEMO to that new directory. No need to recalculate existing successful demos.

Stage only intended files; the public verifier checks the index and rejects unstaged
tracked changes. Inspect the staged diff and keep local logs outside the repository.

```bash
git add -A
git diff --cached --check
python scripts/verify_public_release.py
pump-viewer --version
# Copy the complete candidate index and solved demo archive to the Mac.
mkdir -p ../pv010-transfer
git checkout-index --all --prefix="$(cd ../pv010-transfer && pwd)/source/"
tar -C "$DEMO" -czf ../pv010-transfer/mf6-demos.tar.gz twri transient
```

Transfer `source/` and `mf6-demos.tar.gz` to the Mac. Use a fresh candidate
source directory, not an existing dirty checkout. No commit is needed for local tests.

## macOS: build the local test .app only

Native Apple Silicon Mac with macOS 26+ and Python 3.13.5, in a logged-in GUI session.
The distribution-oriented `build/build.py` continues to require a reviewed LIC-02
stage. Do not bypass or alter that gate for a distributable DMG. For this explicitly
local-only test, use the existing PyInstaller spec directly; no distribution package
or public binary-clearance attestation is generated. This keeps the Qt module
filters and FloPy data collection of the existing spec intact.

```bash
cd /path/to/source
uname -m
sw_vers -productVersion
python3.13 -c 'import sys,platform; assert sys.version_info[:3]==(3,13,5); assert platform.machine()=="arm64"'
python3.13 -m venv .venv
source .venv/bin/activate
python -m pip install -r build/requirements-build.txt -e '.[test]'
python -m PyInstaller --version
python -m pip check
python -m PyInstaller --noconfirm --clean --workpath dist/local-work --distpath dist/local-010 build/pump_viewer.spec
APP="$PWD/dist/local-010/PumpViewer.app"
codesign --force --sign - --timestamp=none "$APP"
codesign --verify --deep --strict --verbose=2 "$APP"
```

Do not mutate the signed app afterward. PyInstaller signs nested Mach-O code;
this final command seals the bundle. No Developer ID, no notarization, no DMG.
If strict verification fails, stop and retain the log; do not use a blanket
recursive signature workaround. Record `pip freeze` and the build log externally.

## Verify frozen app

Extract the copied demo archive into a new directory and run:

```bash
mkdir -p "$HOME/pv010-demos"
tar -xzf /path/to/mf6-demos.tar.gz -C "$HOME/pv010-demos"
python scripts/verify_mf6_app.py --app "$APP" --demos "$HOME/pv010-demos" --output "$HOME/pv010-smoke"
```

The smoke script checks plist version, arm64, ad-hoc signature, frozen CLI,
section stats, two CBC CSV numerical checks and nine PNG exports with sidecars.
Run it in an active GUI session; no solver executable is required on Mac for
these already solved demos. It is not a full numerical or visual validation.

Native interactive checks (close each window before starting the next):

```bash
unset QT_QPA_PLATFORM
"$APP/Contents/MacOS/PumpViewer" --modflow "$HOME/pv010-demos/twri/mfsim.nam"
"$APP/Contents/MacOS/PumpViewer" --modflow "$HOME/pv010-demos/transient/mfsim.nam" --baseline "$HOME/pv010-demos/transient/baseline.npz" --mode drawdown --totim 11
```

Open About (0.10.0 beta), map, 3D, section, budget, 11 transient states and playback.
Check inactive-cell masking and legends; inspect exported images. Open a known
PMWIN model using the toolbar and verify head/drawdown against the previous build.
Also launch from Finder (`open "$APP"`) and check Dock/Cmd-Tab and normal close.
Offscreen Linux startup is not proof of interactive GUI rendering; cycle-2 logs
showed QOpenGLWidget/FBO warnings and timeout exit 124. Return Mac evidence,
Linux pytest logs, JSON checks and smoke outputs. No publishing.
