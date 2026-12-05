# LIC-02 reconciliation — local candidate only

Apply over the previous LIC02 patch, not a clean 47b9f9d tree. No publication or changes to original app. Current binary is 0.10.0 beta. The previous DMG remains local only.

## Mac commands

```bash
cd "$HOME/PumpViewer-build/rel10a/source"
unzip -o "$HOME/Downloads/PumpViewer_REL-1.0-A_LIC02_reconciliation.zip" -d .
PY="$HOME/PumpViewer-build/pv010/source/.venv/bin/python"
E="$HOME/Downloads/LIC02-rel10a-evidence.zip"
APP="$HOME/PumpViewer-build/rel10a/dist/PumpViewer.app"
S="$HOME/Downloads/lic02-rel10a-public-sources"
D2="$HOME/Downloads/lic02-rel10a-reconciled"
"$PY" -B scripts/lic02_rel10a_reconcile.py \
 --evidence "$E" --extra "$HOME/Downloads/LIC02-rel10a-extra.zip" \
 --source-review "$HOME/Downloads/LIC02-rel10a-source-review.zip" \
 --wheel-review "$HOME/Downloads/LIC02-rel10a-wheel-review.zip" \
 --sources "$S" --out "$D2" \
 --pyobjc-source "$HOME/Downloads/pyobjc_core-13.1.tar.gz" --fetch-pyobjc
```
Only the missing PyObjC source archive is downloaded, pinned by SHA256. Existing source archives are rehashed. Use a new D2 if retrying. Inspect reconciliation-summary.json, especially missing_notice_references. This is a conservative notice set, not a statement that all source libraries ship. The script does not approve notice or embedded-code review merely because it copied files.

```bash
P2="$HOME/Downloads/lic02-rel10a-reconciled-package"
"$PY" -B scripts/lic02_rel10a.py package --evidence "$E" --app "$APP" --stage "$D2/stage" --out "$P2"
(cd "$P2" && /usr/bin/shasum -a 256 -c SHA256SUMS.txt)
```

QtCore experiment requires existing Xcode/CLT, cmake and ninja; no brew/sudo. If cmake or ninja absent, install into a separate venv, not production environment:

```bash
"$PY" -m venv "$HOME/Downloads/lic02-qt-tools"
"$HOME/Downloads/lic02-qt-tools/bin/python" -m pip install cmake ninja
export PATH="$HOME/Downloads/lic02-qt-tools/bin:$PATH"
```

```bash
LAB="$HOME/Downloads/lic02-qtcore-rel10a"
PROJECT="$HOME/PumpViewer-build/mm4-final-check"
"$PY" -B scripts/lic02_qtcore_rel10a.py --app "$APP" --evidence "$E" --sources "$S" --lab "$LAB" --project "$PROJECT" --jobs 2
```

Requires at least 25 GiB available and a fresh lab directory. Builds only QtCore, not Pump Viewer. Close the modified GUI normally after verifying map, drawdown, 3D and PNG export to an external directory. Confirm YES only if actually observed. Keep lab source/build/normalized binary and logs; do not distribute modified app. If a command fails, keep logs; no success flag is set. Send reconciliation-summary.json, STAGE_SHA256SUMS.txt, qtcore-review.zip (or failure logs), and new outer manifest/checksums. No need to send the app or full source archive.

## Review status

585/585 native ownership, 811/811 previously unmatched TOC classifications, 141 application module hashes verified in reconstructed tree. 444 native UUID matches across seven wheel packages, 761 member/RECORD checks. Public source download and historical checksums verified. Source flag can be recorded on the historical documented-upstream-chain engineering basis with limitations retained, not as vendor build attestation. The exact application source revision must be published before binary distribution. Remaining notice and embedded-code review requires inspecting actual generated references and checking coverage, not just file ownership. LGPL rights and replacement test require the new source-modified QtCore evidence and applicable source/build instructions. MIT and ad-hoc policy do not override third-party terms. Owner must explicitly approve current candidate, source retention and distribution; official gate remains unchanged.

In the real Git checkout only, stage intended changes after inspecting git status, run git diff --cached --check and python scripts/verify_public_release.py. Do not stage evidence, lab or binaries. No commit/push required for this check.
