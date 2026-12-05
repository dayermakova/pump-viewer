#!/bin/bash
# Explicit network step: no credentials, no publishing, new directory only.
set -euo pipefail
ROOT=$(cd "$(dirname "$0")/.." && pwd)
[ "$#" -eq 1 ] || { echo 'Usage: lic02_verify_sources.sh NEW_DOWNLOAD_DIRECTORY'; exit 2; }
mkdir "$1"
OUT=$(cd "$1" && pwd)
BASE=https://github.com/dayermakova/pump-viewer/releases/download/third-party-sources-v1.0.0
cd "$OUT"
printf 'Anonymous source verification UTC: %s\nURL: %s\n' "$(date -u +%FT%TZ)" "$BASE" > source-verification.log
while read -r hash file; do
  /usr/bin/curl -q --fail --location --proto '=https' --proto-redir '=https' --retry 2 --output "$file" "$BASE/$file"
done < "$ROOT/licensing_templates/historical-source-sha256.txt"
/usr/bin/curl -q --fail --location --proto '=https' --proto-redir '=https' --output SOURCE_SHA256SUMS.txt "$BASE/SOURCE_SHA256SUMS.txt"
/usr/bin/shasum -a 256 -c "$ROOT/licensing_templates/historical-source-sha256.txt" | tee -a source-verification.log
# Verify the published checksum list agrees with our historical trusted list for every file.
while read -r hash file; do
  grep -Fx "$hash  $file" SOURCE_SHA256SUMS.txt >/dev/null
done < "$ROOT/licensing_templates/historical-source-sha256.txt"
/usr/bin/shasum -a 256 SOURCE_SHA256SUMS.txt > published-list.sha256
printf 'PASS anonymous source asset download and historical SHA256 comparison; correspondence review remains separate\n' | tee -a source-verification.log
