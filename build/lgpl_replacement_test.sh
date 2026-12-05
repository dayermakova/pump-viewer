#!/bin/bash
# Run with bash on macOS; original application and replacement binary are read-only inputs.
set -euo pipefail
if [ "$#" -ne 3 ]; then
  echo 'Usage: bash lgpl_replacement_test.sh ORIGINAL.app MODIFIED_QTCORE NEW_OUTPUT_DIR' >&2
  exit 2
fi
APP="$1"; REPLACEMENT="$2"; OUT="$3"
[ -d "$APP" ] && [ -f "$REPLACEMENT" ] && [ ! -e "$OUT" ] || exit 2
mkdir -p "$OUT"
OUT="$(cd "$OUT" && pwd)"
COPY="$OUT/PumpViewer-replacement.app"
ditto "$APP" "$COPY"
FW="$COPY/Contents/Frameworks/PySide6/Qt/lib/QtCore.framework"
TARGET="$FW/Versions/A/QtCore"
[ -f "$TARGET" ] && [ ! -L "$TARGET" ]
# Compare the arm64 install IDs, not the filenames printed on the first line.
lipo -verify_arch arm64 "$TARGET"
lipo -verify_arch arm64 "$REPLACEMENT"
otool -arch arm64 -D "$TARGET" | tail -n +2 > "$OUT/original-id.txt"
otool -arch arm64 -D "$REPLACEMENT" | tail -n +2 > "$OUT/replacement-id.txt"
diff -u "$OUT/original-id.txt" "$OUT/replacement-id.txt"
otool -arch arm64 -L "$TARGET" > "$OUT/original-links.txt"
otool -arch arm64 -L "$REPLACEMENT" > "$OUT/replacement-links.txt"
vtool -arch arm64 -show-build "$REPLACEMENT" > "$OUT/replacement-minos.txt"
# Compare the actual source-modified binary after selecting the arm64 slice.
if [ "$(lipo -archs "$REPLACEMENT")" = arm64 ]; then
  cp "$REPLACEMENT" "$OUT/replacement-arm64"
else
  lipo "$REPLACEMENT" -thin arm64 -output "$OUT/replacement-arm64"
fi
shasum -a 256 "$TARGET" "$OUT/replacement-arm64" > "$OUT/before.sha256"
if cmp -s "$TARGET" "$OUT/replacement-arm64"; then
  echo 'Byte-identical replacement is not a modified-library test' >&2; exit 1
fi
cp "$OUT/replacement-arm64" "$TARGET"
chmod u+x "$TARGET"
# Re-sign the affected framework, then the outer bundle. Never --deep for signing.
codesign --force --sign - --timestamp=none "$FW"
codesign --force --sign - --timestamp=none "$COPY"
codesign --verify --deep --strict --verbose=2 "$COPY" > "$OUT/codesign-verify.txt" 2>&1
shasum -a 256 "$TARGET" > "$OUT/after.sha256"
EXE="$COPY/Contents/MacOS/PumpViewer"
DYLD_PRINT_LIBRARIES=1 "$EXE" --version > "$OUT/version.txt" 2> "$OUT/dyld-version.txt"
DYLD_PRINT_LIBRARIES=1 "$EXE" --help > "$OUT/help.txt" 2> "$OUT/dyld-help.txt"
grep -Fx "pump-viewer ${PV_LGPL_EXPECT_VERSION:-0.10.0 beta}" "$OUT/version.txt"
printf '\nCLI precheck passed. GUI/marker checks STILL REQUIRED.\nCopy: %s\n' "$COPY"
printf 'Run with DYLD_PRINT_LIBRARIES=1 and the same synthetic-project CLI/GUI invocation as RC2; record marker and loaded path.\n'
