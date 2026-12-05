# Pump Viewer 1.0.0 — macOS release runbook (REL-1.0-A)

**Do not publish anything in this runbook.** The current 0.10.x evidence is not an approval of a newly built 1.0.0 executable. The final script intentionally stops on an evidence mismatch. No brew, sudo, Developer ID, notarization, dependency upgrade, full pytest or second QtCore compilation is required. Internet is not used by the new script. Allow several GB of space for independent candidate, replacement copy and final DMG.

## 0. REL100-FIX1 — scope and preserved evidence

Apply this fix over local commit `833f59d` (pre-1.0 evidence snapshot `e209cf4` must remain in Git history). The compiler inherited the release script's `future.annotations` flag, producing a different version-module code object; compilation now uses `dont_inherit=True`. The frozen PYZ reader returns code objects, not marshalled bytes. The two explicitly reviewed first-party modules are checked against the exact old and new sources, including the version and the import-order fix in particles. All other PYZ modules and third-party payload checks remain unchanged. VERSION is now 1.0.0. Budget CLI import order is fixed by deferring the two budget imports until use, without changing calculation logic.

The previous `pv-100-candidate` and failed `lic02-100-technical` directories must remain untouched. The old 0.10.0 beta experiment has passed per operator report; retain the complete lab, `QtCore-normalized`, `qtcore-review.zip` and logs. No new QtCore compilation. Since application code changed, a new PyInstaller candidate and fingerprint are mandatory. Never edit `candidate.json` or copy the experimental QtCore into the distributable app. Original app, earlier DMGs and mm4 are read-only inputs.

## 1. Apply in the actual Git checkout at 833f59d

From the Git checkout containing both commits (not a source-only archive):

```bash
cd "$(git rev-parse --show-toplevel)"
PY="$HOME/PumpViewer-build/pv010/source/.venv/bin/python"
D="$HOME/Downloads"
git log -2 --oneline
git status --short
```

Expected HEAD `833f59d`; the preceding commit is `e209cf4`. Stop if unrelated changes are present. Then:

```bash
unzip -o "$D/PumpViewer_1.0.0_FIX1.zip" -d .
git diff --check
git add -- VERSION scripts/release_100.py scripts/verify_public_release.py \
  src/pump_viewer/analysis/particles.py tests/io/budget/test_budget_i.py \
  tests/build/test_rc_v1.py RELEASE_1_0_0.md
git diff --cached --check
git diff --cached --stat
"$PY" -B scripts/verify_public_release.py
```

The existing venv has an editable installation pointing at a different source tree. Use an explicit checkout PYTHONPATH for source-only checks (no reinstall or dependency changes):

```bash
PYTHONPATH="$PWD/src" "$PY" -B -c 'import pump_viewer; print(pump_viewer.__file__, pump_viewer.__version__)'
PYTHONPATH="$PWD/src" "$PY" -B -m pytest -q \
  tests/io/budget/test_budget_i.py tests/analysis/test_particles_j.py \
  tests/build/test_rc_v1.py::test_single_version_1_0_0 \
  tests/build/test_rc_v1.py::test_artifact_names \
  tests/build/test_k_polish.py::test_release_version \
  tests/build/test_k_polish.py::test_cli_version_flag
```

After the short checks pass, commit locally (no push/tag):

```bash
git commit -m 'Fix frozen source comparison and standalone budget import'
git status --short
```

The last status must be empty. No full pytest required. The source-version check must point to the current checkout's src, not pv010/source/src.

## 2. Build the corrected unapproved candidate once

```bash
C="$D/pv-100-candidate-fix1"
"$PY" -B scripts/release_100.py build --out "$C"
NEWAPP="$C/dist/PumpViewer.app"
EXE="$NEWAPP/Contents/MacOS/PumpViewer"
"$EXE" --version
```

Expect `pump-viewer 1.0.0`. The previous candidate fingerprint belongs to 833f59d, not this new commit. Do not edit or reuse it. All output directories must be new; choose fresh names if a path already exists. The script uses the spec's checkout source path, not the installed editable version. Keep candidate.json and the work/dist folders.

Check the two frozen budget export routes in **separate processes**, at TOTIM 180, without writing into mm4:

```bash
PROJECT="$HOME/PumpViewer-build/mm4-final-check"
CHECK="$(mktemp -d "${TMPDIR:-/tmp}/pv100-budget.XXXXXXXX")"
QT_QPA_PLATFORM=cocoa "$EXE" --pmwin "$PROJECT" --totim 180 \
  --export-budget-csv "$CHECK/budget.csv"
QT_QPA_PLATFORM=cocoa "$EXE" --pmwin "$PROJECT" --totim 180 \
  --export-budget "$CHECK/budget.png"
ls -lh "$CHECK"
"$PY" -B - "$CHECK" <<'PYTHON'
import json, sys
from pathlib import Path
root = Path(sys.argv[1])
for name in ('budget.csv', 'budget.png'):
    p = root / name
    assert p.stat().st_size > 0, name
    m = json.loads((root / (name + '.json')).read_text())
    assert m['totim'] == 180, m['totim']
    print(name, m['totim'], m['totals'], m['terms'])
assert (root / 'budget.png').read_bytes()[:8] == b'\x89PNG\r\n\x1a\n'
PYTHON
```

Both commands must return 0 and create their respective files and JSON sidecars. Inspect totals, drain outflow and discrepancy against mm4. Also check the regular GUI on real mm4 as usual. Do not re-sign or otherwise alter the candidate after build.

## 3. Complete technical LIC-02 review after the ongoing QtCore test passes

The following paths correspond to the earlier steps. Run this in the same Git checkout and same shell (or set PY, D, C and NEWAPP again). No previous stage will be overwritten.

```bash
E="$D/LIC02-rel10a-evidence.zip"
OLDAPP="$HOME/PumpViewer-build/rel10a/dist/PumpViewer.app"
S="$D/lic02-rel10a-public-sources"
D2="$D/lic02-rel10a-reconciled"
LAB="$D/lic02-qtcore-rel10a"
PROJECT="$HOME/PumpViewer-build/mm4-final-check"
T="$D/lic02-100-technical-fix1"
"$PY" -B scripts/release_100.py technical-review \
  --evidence "$E" --extra "$D/LIC02-rel10a-extra.zip" \
  --source-review "$D/LIC02-rel10a-source-review.zip" \
  --wheel-review "$D/LIC02-rel10a-wheel-review.zip" --sources "$S" \
  --pyobjc-source "$D/pyobjc_core-13.1.tar.gz" \
  --stage "$D2/stage" --stage-sums "$D2/STAGE_SHA256SUMS.txt" \
  --original "$OLDAPP" --candidate "$NEWAPP" \
  --qtcore-review "$LAB/qtcore-review.zip" --replacement "$LAB/QtCore-normalized" \
  --project "$PROJECT" --out "$T"
```

Use the new technical output directory shown above; the failed directory must not be deleted or reused. The script validates the original evidence archive, exact original app, reconciled stage checksums, ownership of all 585 native components and 811 prior unmatched TOC entries, mapping to original notices (independently regenerates and compares every notice hash from the same verified archives and PyObjC sdist), anonymous source access and historical checksums, wheel evidence and QtCore result/logs/actual normalized binary. It compares all third-party bundle payload paths, code and data with the new candidate; native signature-only changes are allowed only after stripping signatures **on temporary copies** and comparing identical bytes. It compares executable archive membership and runtime options, bootstrap code, PYZ bytecode, bootloader code and UUID, and non-version plist keys. Stdlib archive metadata can differ but all actual members must match. Only the two explicitly allowed first-party modules may change: `pump_viewer` (version) and `pump_viewer.analysis.particles` (import order). Both old and new frozen bodies must match their respective source snapshots; no module is silently skipped. It fails if the new candidate differs materially. Do not override that failure or mark the stage approved: send the mismatch so that we can review the new component.

The already built source-modified QtCore is then used on a separate copy of the exact 1.0.0 app, without recompilation. Confirm Head, Drawdown, 3D and PNG export (outside mm4), close normally, enter `YES` only if all four worked. The marker, dyld path, signature, original unchanged and different replacement hash must be confirmed by the script.

### Technical reviewer confirmations (not Daria's owner approval)

The 638 notices and zero unclassified paths are important evidence, **not sufficient in isolation** for a claim of full licence coverage. The tool creates `notice-review-index.json` with component/notice mappings, exact file hashes and attribution exceptions. Review the actual stage and original text before answering. Three explicit prompts require concrete findings, not simply a repeated yes. If a technical reviewer is not ready to make these findings, stop, send `notice-review-index.json`, reconciliation summary and a ZIP of the actual stage to the assistant for substantive review; do not make unsupported assertions. The script does not automatically infer these three conclusions from file counts.

- `NOTICES REVIEWED`: check the component rows and their complete licence/attribution notices, including PyObjC Core, PySide6 Essentials, Shiboken6, font licences and the documented Wayland-only exception. Each row must point to nonempty original texts; review appropriateness and any obligations not covered by a root package licence.
- `EMBEDDED REVIEWED`: check actual Qt/PySide modules, Qt attribution scope, VTK/Viskores vendor code including Eigen, GL2PS, FreeType and IJG as applicable, Pillow codec/font feature notices, Miniforge Python/native library terms and PyInstaller exception. Verify exact source correspondence limitations are acceptable and any needed supplemental source/build materials are available. An unresolved embedded component or source obligation blocks this step.
- `RIGHTS REVIEWED`: check LGPL source-access and replacement instructions, actual final replacement result and availability of necessary source/build material, no restrictions on modification or reverse engineering for debugging such changes. A single QtCore replacement is evidence of this workflow, not proof of every possible replacement.

The fourth flag `modified_library_test_ready` is derived from the two actual experiments and supporting logs. The tool writes a fresh technical stage with `owner_licence_approved=false`, six true flags, `REVIEW_PENDING`, component mapping finalized, and an evidence record bound to the exact app fingerprint, stage hashes and source commit. The old stage remains unchanged. If any check fails no approved stage is written. Keep the logs.

## 4. Owner approval — only after six flags are technically reviewed

Daria must explicitly approve this exact 1.0.0 candidate and its distribution. Display the required statement with the actual source commit, candidate fingerprint and reviewed payload hash:

```bash
"$PY" -B scripts/release_100.py owner-statement --stage "$T/stage"
```

The first line is:

> I, Daria Ermakova, approve the MIT application licence and distribution of this exact Pump Viewer 1.0.0 macOS arm64 candidate, with third-party terms, corresponding source access and LGPL modification rights preserved.

Save the **complete four-line statement**, including its three generated identifiers, in `$D/lic02-100-owner-statement.txt` only after Daria has explicitly confirmed it. The display command does not create approval. Do not create a statement on her behalf.

```bash
"$PY" -B scripts/release_100.py owner-approve \
  --stage "$T/stage" --owner-statement "$D/lic02-100-owner-statement.txt"
"$PY" -B build/lic02.py check "$T/stage"
```

The script records her supplied statement (not cryptographic proof of identity), checks unchanged technical payload and source commit, invokes the original `lic02.freeze` / `check_review`, and only then records `APPROVED_FOR_RC_BUILD`. Do not run the old generic `owner-decisions` helper for this release. The original gate in `build/lic02.py` is unchanged. Before actual public distribution, publish the exact Git source commit/tag and satisfy all source-access obligations; these commands perform no publication.

## 5. Final installer (no second PyInstaller build)

```bash
P="$D/pump-viewer-1.0.0-final"
"$PY" -B scripts/release_100.py package \
  --stage "$T/stage" --candidate "$NEWAPP" --out "$P"
(cd "$P" && /usr/bin/shasum -a 256 -c SHA256SUMS.txt)
/usr/bin/codesign --verify --deep --strict "$P/image-root/PumpViewer.app"
/usr/bin/hdiutil verify "$P/PumpViewer-1.0.0-macos-arm64.dmg"
```

Produces `PumpViewer-1.0.0-macos-arm64.dmg`, `image-root/PumpViewer.app`, `build-manifest.json`, `SHA256SUMS.txt`, signing/mount/verification logs. The final name is not emitted before the existing seven-flag gate and the exact-candidate checks pass. Licences and manifest are inserted before seal; `lic02.verify_bundle` checks their hashes in the sealed and mounted app. The original candidate remains unchanged, the experimental QtCore is never packaged, and the mounted app fingerprint must match the sealed app. No app is installed under Applications. The manifest explicitly records that public source publication is not verified; **do not upload** until the exact source commit is available and the owner authorizes publication.

## Short optional version checks (no full regression cycle)

```bash
"$PY" -B -m pytest -q tests/build/test_rc_v1.py::test_single_version_1_0_0 \
  tests/build/test_rc_v1.py::test_artifact_names tests/build/test_k_polish.py::test_release_version \
  tests/build/test_k_polish.py::test_cli_version_flag
```

The release script's old-candidate check requires all the earlier evidence files with their previously verified SHA-256. It is intentionally not a general-purpose automatic licence clearance tool for other builds. It has not been run on this Mac yet. The historical 0.10.x acceptance numbers remain historical. FIX1 was checked on Linux/Python 3.13 with 29 passed, 3 skipped in the short budget/particle/version set; code-object comparison matched source and rejected deliberate modifications. Native PyInstaller archive comparison, frozen PNG export and final QtCore repeat are not yet executed here. If any stage stops, preserve the original outputs and send the actual traceback/logs; do not edit the flags manually. Keep the experimental library and technical evidence private, retain source/build materials and review the exact final DMG before publication.
