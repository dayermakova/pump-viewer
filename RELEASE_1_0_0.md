# Pump Viewer 1.0.0 — macOS release runbook (FIX2)

**Local release preparation only. No push, tag or publication in these commands.** Apply over clean commit `eaa6e41` (FIX1). The old application, mm4, earlier output folders, and the original QtCore experiment remain read-only. No dependency changes, no full pytest, no second PyInstaller build or QtCore compilation are required for the exact existing FIX1 candidate.

## 0. What FIX2 changes

The UUID of the console executable is not the UUID of its unmodified bootloader. PyInstaller 6.16.0 `update_exe_identifier` computes the first 16 bytes of SHA-1 over the complete embedded PKG (including TOC and cookie), followed by the raw original arm64 bootloader UUID. See the upstream implementation at https://github.com/pyinstaller/pyinstaller/blob/v6.16.0/PyInstaller/utils/osx.py . The audited installed console `run` is validated against its original RECORD (SHA-256 and size). Its UUID is `624D815B-97B5-35EF-B89C-A65D4F0031F8`. The old executable must reproduce `7C24E532-BB4E-6B9E-210D-9B650D80A5B4`; the exact FIX1 candidate must reproduce `A0057009-4415-759A-3067-E80D54E4ED97`. All 16 bytes are verified, without RFC UUID bit masking. The complete native prefix must be byte-identical after normalization of only LC_UUID, the extended __LINKEDIT filesize/vmsize, LC_SYMTAB strsize and LC_CODE_SIGNATURE offset/size. These ranges are validated; all code, other load commands (including dylib timestamps), section contents, symbols and padding before the PKG are still compared. Archive code comparison is unchanged. For re-signing after approval, the complete PKG and UUID must remain identical, in addition to the native prefix. Only validated signature fields may differ. ZIP timestamps and ad-hoc resource seals remain distinct from reviewed executable content.

The 0.10.x experiment is already complete per operator report; its exact ZIP SHA-256 is required. The modified library is reused for the final 1.0.0 replacement GUI check. The seven-flag gate in `build/lic02.py` is unchanged. A new owner-independent stage preflight checks the actual required documents, final component mapping, notice files, and technical review binding before requesting Daria's explicit statement.

FIX2 changes only `scripts/release_100.py` and this runbook. The candidate built at `eaa6e416516d56103b52d5a481900854c26a27ff` may be reused only when its fingerprint is exactly `0e62c91e0a1bf7ce21465b03015bb1a6ee2e614354425dc9825f48bdbaec0987`, the metadata matches the reviewed stack, the commit is an ancestor of the current clean checkout, and **only these two files differ**. Both the actual build commit and the review tool commit are recorded separately. Never edit candidate.json to claim a rebuild, never re-sign the input app, and never distribute an experimental replacement app.

## 1. Apply in the actual Git checkout

```bash
cd "$(git rev-parse --show-toplevel)"
PY="$HOME/PumpViewer-build/pv010/source/.venv/bin/python"
D="$HOME/Downloads"
git log -3 --oneline
git status --short
```

Expected HEAD `eaa6e41` and no changes. Then:

```bash
unzip -o "$D/PumpViewer_1.0.0_FIX2.zip" -d .
git diff --check
git add -- scripts/release_100.py RELEASE_1_0_0.md
git diff --cached --check
git diff --cached --stat
"$PY" -B scripts/verify_public_release.py
git commit -m 'Verify PyInstaller PKG-derived UUID and preserve exact FIX1 candidate'
git status --short
```

The last status must be empty. Do not push. `git diff --name-only eaa6e41 HEAD` must list exactly the two patched files.

## 2. Reuse the already built FIX1 candidate

```bash
C="$D/pv-100-candidate-fix1"
NEWAPP="$C/dist/PumpViewer.app"
EXE="$NEWAPP/Contents/MacOS/PumpViewer"
cat "$C/candidate.json"
"$EXE" --version
/usr/bin/codesign --verify --deep --strict "$NEWAPP"
```

Expected 1.0.0 and the full fingerprint listed above. FIX1 already passed the budget PNG and CSV export on mm4 TOTIM 180 (in 4602.8013, out 4603.9922, DRAINS out 507.9385, discrepancy -0.03%). Do not repeat the build or the exports unless you specifically want to. Preserve all earlier output folders.

## 3. Complete technical LIC-02 review after the ongoing QtCore test passes

The following paths correspond to the earlier steps. Run this in the same Git checkout and same shell (or set PY, D, C and NEWAPP again). No previous stage will be overwritten.

```bash
E="$D/LIC02-rel10a-evidence.zip"
OLDAPP="$HOME/PumpViewer-build/rel10a/dist/PumpViewer.app"
S="$D/lic02-rel10a-public-sources"
D2="$D/lic02-rel10a-reconciled"
LAB="$D/lic02-qtcore-rel10a"
PROJECT="$HOME/PumpViewer-build/mm4-final-check"
T="$D/lic02-100-technical-fix2"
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

Use the new technical output directory shown above; the failed directory must not be deleted or reused. The script validates the original evidence archive, exact original app, reconciled stage checksums, ownership of all 585 native components and 811 prior unmatched TOC entries, mapping to original notices (independently regenerates and compares every notice hash from the same verified archives and PyObjC sdist), anonymous source access and historical checksums, wheel evidence and QtCore result/logs/actual normalized binary. It compares all third-party bundle payload paths, code and data with the new candidate; native signature-only changes are allowed only after stripping signatures **on temporary copies** and comparing identical bytes. It compares executable archive membership and runtime options, bootstrap code, PYZ bytecode, the complete normalized native prefix, the exact PyInstaller UUID derivation, and non-version plist keys. Stdlib archive metadata can differ but all actual members must match. Only the two explicitly allowed first-party modules may change: `pump_viewer` (version) and `pump_viewer.analysis.particles` (import order). Both old and new frozen bodies must match their respective source snapshots; no module is silently skipped. It fails if the new candidate differs materially. Do not override that failure or mark the stage approved: send the mismatch so that we can review the new component.

The already built source-modified QtCore is then used on a separate copy of the exact 1.0.0 app, without recompilation. Confirm Head, Drawdown, 3D and PNG export (outside mm4), close normally, enter `YES` only if all four worked. The marker, dyld path, signature, original unchanged and different replacement hash must be confirmed by the script.

### Technical reviewer confirmations (not Daria's owner approval)

The 638 notices and zero unclassified paths are important evidence, **not sufficient in isolation** for a claim of full licence coverage. The tool creates `notice-review-index.json` with component/notice mappings, exact file hashes and attribution exceptions. Review the actual stage and original text before answering. Three explicit prompts require concrete findings, not simply a repeated yes. If a technical reviewer is not ready to make these findings, stop, send `notice-review-index.json`, reconciliation summary and a ZIP of the actual stage to the assistant for substantive review; do not make unsupported assertions. The script does not automatically infer these three conclusions from file counts.

- `NOTICES REVIEWED`: check the component rows and their complete licence/attribution notices, including PyObjC Core, PySide6 Essentials, Shiboken6, font licences and the documented Wayland-only exception. Each row must point to nonempty original texts; review appropriateness and any obligations not covered by a root package licence.
- `EMBEDDED REVIEWED`: check actual Qt/PySide modules, Qt attribution scope, VTK/Viskores vendor code including Eigen, GL2PS, FreeType and IJG as applicable, Pillow codec/font feature notices, Miniforge Python/native library terms and PyInstaller exception. Verify exact source correspondence limitations are acceptable and any needed supplemental source/build materials are available. An unresolved embedded component or source obligation blocks this step.
- `RIGHTS REVIEWED`: check LGPL source-access and replacement instructions, actual final replacement result and availability of necessary source/build material, no restrictions on modification or reverse engineering for debugging such changes. A single QtCore replacement is evidence of this workflow, not proof of every possible replacement.

The fourth flag `modified_library_test_ready` is derived from the two actual experiments and supporting logs. The tool writes a fresh technical stage with `owner_licence_approved=false`, six true flags, `REVIEW_PENDING`, component mapping finalized, and an evidence record bound to the exact app fingerprint, stage hashes and actual build commit and separate review tool commit. The old stage remains unchanged. If any check fails no approved stage is written. Keep the logs.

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

The script records her supplied statement (not cryptographic proof of identity), checks unchanged technical payload and review checkout commit, invokes the original `lic02.freeze` / `check_review`, and only then records `APPROVED_FOR_RC_BUILD`. Do not run the old generic `owner-decisions` helper for this release. The original gate in `build/lic02.py` is unchanged. Before actual public distribution, publish the exact built source commit (`eaa6e41`) and the FIX2 release-tool descendant, and satisfy all source-access obligations; these commands perform no publication.

## 5. Final installer (no second PyInstaller build)

```bash
P="$D/pump-viewer-1.0.0-final-fix2"
"$PY" -B scripts/release_100.py package \
  --stage "$T/stage" --candidate "$NEWAPP" --out "$P"
(cd "$P" && /usr/bin/shasum -a 256 -c SHA256SUMS.txt)
/usr/bin/codesign --verify --deep --strict "$P/image-root/PumpViewer.app"
/usr/bin/hdiutil verify "$P/PumpViewer-1.0.0-macos-arm64.dmg"
```

Produces `PumpViewer-1.0.0-macos-arm64.dmg`, `image-root/PumpViewer.app`, `build-manifest.json`, `SHA256SUMS.txt`, signing/mount/verification logs. The DMG keeps an `.unverified.dmg` suffix until the gate, seal verification, mounted-app comparison and unchanged-input checks have passed; only then does it receive the final name. Licences and manifest are inserted before seal; `lic02.verify_bundle` checks their hashes in the sealed and mounted app. The original candidate remains unchanged, the experimental QtCore is never packaged, and the mounted app fingerprint must match the sealed app. No app is installed under Applications. The manifest explicitly records that public source publication is not verified; **do not upload** until the exact source commit is available and the owner authorizes publication.

## Short optional version checks (no full regression cycle)

```bash
"$PY" -B -m pytest -q tests/build/test_rc_v1.py::test_single_version_1_0_0 \
  tests/build/test_rc_v1.py::test_artifact_names tests/build/test_k_polish.py::test_release_version \
  tests/build/test_k_polish.py::test_cli_version_flag
```

The release script requires the earlier evidence files with their previously verified SHA-256. It is not a general-purpose automatic licence clearance tool for other builds. The FIX2 native parser, candidate reuse rule and approval/package control flow are exercised on synthetic data; actual Mac PKG UUID validation, final replacement GUI and actual final DMG signing/mount are not yet confirmed. The existing FIX1 application has already passed the operator's source/version and budget export checks. The historical 0.10.x acceptance numbers remain historical. If any stage stops, preserve the original outputs and send the actual traceback/logs; do not edit the flags manually. Keep the experimental library and technical evidence private, retain source/build materials and review the exact final DMG before publication.
