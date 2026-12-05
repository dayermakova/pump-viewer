# Pump Viewer 1.0.0 — macOS release runbook (REL-1.0-A)

**Do not publish anything in this runbook.** The current 0.10.x evidence is not an approval of a newly built 1.0.0 executable. The final script intentionally stops on an evidence mismatch. No brew, sudo, Developer ID, notarization, dependency upgrade, full pytest or second QtCore compilation is required. Internet is not used by the new script. Allow several GB of space for independent candidate, replacement copy and final DMG.

## 0. Keep the current experiment intact

Let the currently running `lic02_qtcore_rel10a.py` finish on the **old 0.10.0 beta** app. Retain the whole lab, including `QtCore-normalized`, `qtcore-review.zip` and logs. The original beta app, previous local-only DMG, reconciled stage and mm4 must not be changed. Do not copy the modified QtCore into the distributable app. The helper's default version check remains 0.10.0 beta for that already-running experiment; the final repeat explicitly sets `PV_LGPL_EXPECT_VERSION=1.0.0`.

## 1. Apply in the real Git checkout

The build-source snapshot under `~/PumpViewer-build/rel10a/source` has no `.git`; the new release must be traceable to a real clean commit. Use the existing Git checkout on branch `feature/mf6-mvp-01`, which already contains eeb3c01 plus the two LIC-02 overlays. If the overlays were applied only to the non-Git snapshot, apply them in this checkout first. Do not overwrite or reset unrelated work. From the actual checkout:

```bash
GITROOT="$(git rev-parse --show-toplevel)"
cd "$GITROOT"
PY="$HOME/PumpViewer-build/pv010/source/.venv/bin/python"
D="$HOME/Downloads"
unzip -o "$D/PumpViewer_1.0.0_final_transition.zip" -d .
git status --short
git diff --check
# Stage the intended source/docs edits ONLY after inspecting git status/diff.
git add -- CHANGELOG.md KNOWN_LIMITATIONS.md README.md README.ru.md THIRD_PARTY_NOTICES THIRD_PARTY_NOTICES.md \
  build/build.py build/lgpl_replacement_test.sh build/manifest.template.json build/pump_viewer.spec build/rc_tools.py \
  docs/index.html pyproject.toml src/pump_viewer/__init__.py \
  tests/build/test_k_polish.py tests/build/test_rc_v1.py tests/ui/test_gate2.py tests/animation/test_export_v1_stage8.py \
  scripts/verify_mf6_app.py scripts/verify_mvp16_app.py scripts/verify_public_release.py scripts/build_rel10a_local_mac.sh \
  scripts/release_100.py RELEASE_NOTES_v1.0.0.md RELEASE_1_0_0.md
# Include the previous, not-yet-committed LIC-02 source files (not generated evidence):
git add -- licensing_templates REL_1_0_A_LIC02.md REL_1_0_A_LIC02_RECONCILIATION.md scripts/lic02*.py scripts/lic02*.sh
git diff --cached --check
"$PY" -B scripts/verify_public_release.py
git diff --cached --stat
git commit -m 'Prepare Pump Viewer 1.0.0 and exact-candidate LIC-02 release workflow'
git status --short
```

The last status must be empty. No push/tag. All output paths below are new, independent directories. If one already exists use another name, not removal of prior evidence. The script checks the exact pinned arm64 environment and builds from this checkout; no pip reinstall is necessary for the PyInstaller spec because it uses the checkout's src path. For a separate source installation the package metadata is 1.0.0; install into an environment as usual. Historical beta notes and evidence deliberately retain historical version numbers.

## 2. Build the unapproved 1.0.0 candidate once

This can be done separately from approval. Keep the work and dist directories intact. This is **not** a distributable DMG. The existing stable macOS `build/build.py` route now redirects to the candidate-specific workflow, so it cannot produce a stable installer from a generic historical stage.

```bash
C="$D/pv-100-candidate"
"$PY" -B scripts/release_100.py build --out "$C"
NEWAPP="$C/dist/PumpViewer.app"
"$NEWAPP/Contents/MacOS/PumpViewer" --version
```

Expected: `pump-viewer 1.0.0`, stable channel, CFBundleShortVersionString and CFBundleVersion 1.0.0. `candidate.json` records its exact full file/link fingerprint and Git commit. Open the unmodified candidate on real mm4 as usual and verify the loading dialog, map/3D and drawdown reference selector. No georef or other file should be written into mm4. Do not sign or otherwise change the candidate after this step.

## 3. Complete technical LIC-02 review after the ongoing QtCore test passes

The following paths correspond to the earlier steps. Run this in the same Git checkout and same shell (or set PY, D, C and NEWAPP again). No previous stage will be overwritten.

```bash
E="$D/LIC02-rel10a-evidence.zip"
OLDAPP="$HOME/PumpViewer-build/rel10a/dist/PumpViewer.app"
S="$D/lic02-rel10a-public-sources"
D2="$D/lic02-rel10a-reconciled"
LAB="$D/lic02-qtcore-rel10a"
PROJECT="$HOME/PumpViewer-build/mm4-final-check"
T="$D/lic02-100-technical"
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

The script validates the original evidence archive, exact original app, reconciled stage checksums, ownership of all 585 native components and 811 prior unmatched TOC entries, mapping to original notices (independently regenerates and compares every notice hash from the same verified archives and PyObjC sdist), anonymous source access and historical checksums, wheel evidence and QtCore result/logs/actual normalized binary. It compares all third-party bundle payload paths, code and data with the new candidate; native signature-only changes are allowed only after stripping signatures **on temporary copies** and comparing identical bytes. It compares executable archive membership and runtime options, bootstrap code, PYZ bytecode, bootloader code and UUID, and non-version plist keys. Stdlib archive metadata can differ but all actual members must match. Only the application's central version module may change. It fails if the new candidate differs materially. Do not override that failure or mark the stage approved: send the mismatch so that we can review the new component.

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

The release script's old-candidate check requires all the earlier evidence files with their previously verified SHA-256. It is intentionally not a general-purpose automatic licence clearance tool for other builds. It has not been run on this Mac yet. The historical 0.10.x acceptance numbers remain historical. If any stage stops, preserve the original outputs and send the actual traceback/logs; do not edit the flags manually. Keep the experimental library and technical evidence private, retain source/build materials and review the exact final DMG before publication.
