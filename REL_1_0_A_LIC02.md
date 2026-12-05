# REL-1.0-A / LIC-02 — technical evidence continuation

**Scope:** base eeb3c017352e9edb5987e75701cf574318ef08e5, reported by the operator. Inspected binary remains Pump Viewer 0.10.0 beta, macOS arm64, ad-hoc. This patch changes notice documents and adds evidence/packaging tools; no application code, version, dependency or official release gate changes. No publishing is performed. A new product-version build would require a new artifact audit.

## Findings from the supplied exact evidence

Evidence ZIP SHA-256: `43abaf85966e370aab042684f82442e01b997eb10db2cb700eb8f17506cf6693`. Inventory: 1,594 files and links; 585 Mach-O files, all arm64; 13 Qt frameworks; 55 installed distributions. Before/after codesign checks and content audit passed. Both Analysis/COLLECT/BUNDLE and PYZ TOCs are present. The build had an internal manifest, but the external final manifest and SHA256SUMS were absent. The source copy lacked Git metadata, so the exact source commit is a reported value, not established by that copy.

COLLECT/PYZ source path reconciliation against installed RECORDs gives 36 unambiguous distributions. 811 entries are not assigned to a unique RECORD (455 PYMODULE, 286 SYMLINK, 56 EXTENSION, 11 BINARY, 2 DATA, 1 EXECUTABLE); these include standard-library modules, Pump Viewer code, symlinks, bootloader and a shared PySide6 namespace. The latter is claimed by several installed Qt wheels, including the PDF/WebEngine distributions, but actual excluded module/framework names were not observed in the candidate. A shared namespace claim is not proof of shipping the excluded modules. 517 native files have a uniquely matched distribution RECORD path and 68 do not (56 standard-library extensions, 11 top-level native libraries and the executable). 96 upstream Python notice files and 22 observed bundled notice files are collected, plus common license texts and a DejaVu notice matched to the application font bytes. These counts do not constitute full coverage. Installed pyobjc-core, PySide6_Essentials and shiboken6 have no collected license text in the evidence. There are also 368 native VTK-family and 24 Pillow-family files; native subcomponents need their own mapping and notices. CPython 3.13.13 and top-level native libraries originate in Miniforge; exact package records, recipes and license texts are missing. The wheel cache listing does not contain the relevant original wheels.

On case-insensitive macOS the collector's `otool-L` and `otool-l` file names collided; load-command text and all 585 UUIDs survived, but separate `-L` output did not. The supplemental collector stores both outputs under distinct JSON keys. No prohibited QtPdf/WebEngine/PDFium, Readline, FFmpeg or named Pillow GPL-risk libraries were observed in the paths/load-command names inspected. That does not establish absence of embedded code. The source-only release page was publicly visible; actual archive bytes have not yet been downloaded and checked in this review. The previous historical corresponding-source and replacement evidence is not automatically inherited.

## 1. Apply and generate the draft stage

Run in the existing Mac environment (no sudo or brew). The supplied ZIP must be in Downloads. The evidence ZIP must remain unchanged.

```bash
cd "$HOME/PumpViewer-build/rel10a/source"
unzip -o "$HOME/Downloads/PumpViewer_REL-1.0-A_LIC02.zip" -d .
PY="$HOME/PumpViewer-build/pv010/source/.venv/bin/python"
E="$HOME/Downloads/LIC02-rel10a-evidence.zip"
APP="$HOME/PumpViewer-build/rel10a/dist/PumpViewer.app"
D="$HOME/Downloads/lic02-rel10a-draft"
"$PY" -B scripts/lic02_rel10a.py prepare --evidence "$E" --out "$D"
cat "$D/inventory-summary.json"
```

The new stage is outside the public source tree. It contains the actual notice copies, draft documents, native inventory, unresolved records and a pending review file. The draft must not be used as PV_LIC02_DIR for an official build, and the original source archive and original .app are not modified by preparation. If the output directory exists, choose another name; no existing folder is deleted.

## 2. Package an exact local candidate, not an unreviewed new build

Because the application code is unchanged, retain the exact inspected Mach-O payload rather than recompiling it. The script compares the original and copied application against every archived file hash, size, mode and link target, adds the draft stage before signing, signs only the outer copy, verifies it, creates UDZO DMG, verifies the DMG and mounted app, checks all bundled document hashes and writes external manifests after signing. The original app is checked again. It does not replace an installed app. Internal manifest records the previous source commit as reported and the original evidence digest; external manifest records actual artifact hash and signature checks. This is **LOCAL ONLY**, not the official build route. A different .app is rejected.

```bash
P="$HOME/Downloads/lic02-rel10a-local-package"
"$PY" -B scripts/lic02_rel10a.py package --evidence "$E" \
  --app "$APP" --stage "$D/stage" --out "$P"
(cd "$P" && /usr/bin/shasum -a 256 -c SHA256SUMS.txt)
/usr/bin/codesign --verify --deep --strict "$P/image-root/PumpViewer.app"
open -n "$P/image-root/PumpViewer.app" --args --pmwin "$HOME/PumpViewer-build/mm4-final-check"
```

If a clean source rebuild is necessary, the existing local command is `PYTHON="$PY" /bin/bash scripts/build_rel10a_local_mac.sh`. It generates a new candidate and new work directory; the existing evidence cannot approve that build. Recollect evidence and reconcile the new binary rather than changing the expected hash. Do not publish either local candidate.

## 3. Collect the missing technical evidence

Offline: this script reads the same app, build-environment files referenced by the TOCs, installed RECORDs, Miniforge conda-meta records, cached conda licenses/recipes, and separate otool dependencies/load commands. It checks hashes of the currently installed sources, not a reconstruction of past filesystem state. Source metadata can be compared with the actual Git checkout using `--git` (the separate path where the eeb3c01 commit exists). The notice patch naturally changes two tracked documents; selected originally collected source files are separately compared with the Git commit. The collector does not mutate app, source or environment.

```bash
"$PY" -B scripts/lic02_extra_evidence.py --evidence "$E" \
  --source "$HOME/PumpViewer-build/rel10a/source" --app "$APP" \
  --output "$HOME/Downloads/LIC02-rel10a-extra.zip"
```

To include the separate Git checkout, append `--git "$GITROOT"` with the actual repository path on Mac. This path was not supplied, so it is not guessed. Use a new output name if repeating the command. Do not include an unrelated repository.

Online, explicit anonymous source-download check (no installs):

```bash
S="$HOME/Downloads/lic02-rel10a-public-sources"
/bin/bash scripts/lic02_verify_sources.sh "$S"
"$PY" -B scripts/lic02_source_notices.py --sources "$S" \
  --output "$HOME/Downloads/LIC02-rel10a-source-review.zip"
```

This downloads the existing seven release assets (including checksum list), checks the historical expected SHA-256 values, compares the public checksum list, and collects relevant upstream copyright/license/attribution candidates and historical build-materials evidence into a small review ZIP. It does not execute source-archive content or mark correspondence verified. Retain the original downloads. Matching archive hashes establish those downloaded bytes, not correspondence of every current binary. The historical release does not cover every current component, and vendor patch/build provenance gaps remain.

Fresh wheel comparison (explicit online download; can omit `--download` and point to a directory of existing wheels):

```bash
"$PY" -B scripts/lic02_wheel_evidence.py --evidence "$E" \
  --wheel-dir "$HOME/Downloads/lic02-rel10a-wheels" --download \
  --output "$HOME/Downloads/LIC02-rel10a-wheel-review.zip"
```

By default checks PySide6 Essentials, shiboken6, VTK, Pillow, PyObjC core/Cocoa and certifi. `--all` extends to all uniquely matched distributions. It does not install wheels. It compares wheel tags, public PyPI SHA-256 metadata when available during explicit downloads, archived RECORD entries and actual wheel member hashes; for native members it compares arm64 LC_UUID to the exact inspected app (codesign and install-name changes make raw native hashes unsuitable for that comparison). It reports all missing/mismatched items rather than passing them automatically. Fresh wheel comparisons support provenance, but do not prove the exact original downloaded wheels or exact corresponding source. Check archive logs for private paths/URLs before sharing. Send the three small evidence ZIPs and package build-manifest.json/SHA256SUMS.txt (not the DMG, source archives or wheel binaries).

## 4. Seven gates and required decisions

| Gate | State now | Required closure |
|---|---|---|
| owner_licence_approved | FALSE | Explicit MIT 0.10.x distribution decision from copyright owner; historical proprietary decision is obsolete. |
| owner_adhoc_distribution_approved | TRUE | Existing owner instruction approves ad-hoc/no notarization as the signing policy; not permission to publish binary. |
| notice_mapping_reviewed | FALSE | Resolve unmapped/ambiguous entries, review exact notice coverage including Qt, PyObjC, Python and fonts. |
| native_and_embedded_components_reviewed | FALSE | Reconcile Qt/VTK/Pillow/Miniforge subcomponents, licenses, build configurations and applicable source obligations. |
| source_correspondence_and_access_verified | FALSE | Verify public asset SHA-256; reconcile exact current wheels/native sources and source coverage, ensure retained public corresponding sources and current application source revision. |
| lgpl_rights_preserved | FALSE | MIT text and draft guide preserve rights in principle; final notices, accessible source and actual runnable replacement route must be reviewed. |
| modified_library_test_ready | FALSE | Current candidate needs a compatible source-modified QtCore, documented marker, replacement and actual GUI smoke; prior RC evidence cannot alone close it. |

No technical flag is silently promoted. Once the source and component review is complete, the owner decision and review attestations must be recorded in a fresh external staging directory, final inventory reviewed and notices complete, then existing `build/lic02.py freeze` and `check` must succeed. Official `PV_LIC02_DIR` build remains locked until then; after official build the final binary must again be reconciled with the reviewed mapping and verified with `build/lic02.py verify-bundle` and native/content audits. Do not edit the existing gate to permit a pending stage. Source/rights review should follow actual applicable LGPL/GPL terms; these are technical checks, not a legal opinion.

For the replacement step, preserve old source-modified QtCore and build provenance if still available. Run only on a fresh copy using the existing script:

```bash
/bin/bash build/lgpl_replacement_test.sh "$APP" "$MODIFIED_QTCORE" "$HOME/Downloads/lic02-rel10a-qtcore-test"
```

`MODIFIED_QTCORE` must be a real compatible source-modified binary, not a renamed identical original or a signature-only change. The script only reports CLI precheck. Record actual GUI launch, loaded library path/marker, representative functions and normal shutdown; send output logs, patch and build instructions. If absent, the modified library must be prepared from the matching source before this gate can close.
