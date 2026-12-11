# REL-1.0-A — local validation patch (items 2–5)

Base: `47b9f9d8afca493c902726971d8f2d1a9f0ded28`. Product remains 0.10.0 beta.
Local macOS arm64 validation only. No binary distribution, release, push or notarization.
The official `build/build.py` and LIC-02 checks remain unchanged.

## Apply and verify source policy

From the clean source checkout at the stated base, extract the overlay ZIP into the repository root.
Review `git diff --stat` and `git status --short`. Stage the intended source changes only:

```bash
git add -u
git add scripts/build_rel10a_local_mac.sh REL_1_0_A_LOCAL.md
git diff --cached --check
python scripts/verify_public_release.py
```

This verifier checks the Git index; it is not a binary licence clearance. No commit is required.

## Build and package on the Mac

Activate the existing pinned native Python 3.13 environment. Do not upgrade any dependencies.

```bash
/bin/bash scripts/build_rel10a_local_mac.sh
```

The script prints `APP=`, `DMG=` and `EVIDENCE=`. Both artifacts are in an isolated temporary directory.
It checks architecture and the existing content-path audit, writes an explicitly local/pending LIC-02
manifest before the final ad-hoc signature, verifies the signature, copies the complete sealed app
with `ditto`, creates a UDZO disk image and verifies the app inside the mounted read-only image.
The external manifest and SHA-256 file describe the image; no content is added to the sealed app.
No installed application is replaced. Run `shasum -a 256 -c SHA256SUMS.txt` from the evidence directory.

The reference selector is for the structured viewer (PMWIN, classic MODFLOW DIS, MF6 DIS).
DISV has its existing separate workflow. Report, map/section export and animation provenance have
been updated where possible, but native rendering and the complete export route for every new
reference remain to be accepted separately. No long test cycle was added.

## Outstanding LIC-02

Do not distribute either local artifact. The separate release gate still requires reviewed evidence
from the exact 0.10.x bundle, updated MIT owner approval, third-party notices and corresponding source
checks, Qt/PySide replacement instructions and a replacement test on the current app. Historical RC
or 0.9.0 evidence is not current clearance. Preserve the exact build candidate and the evidence
directory for the next cycle: build environment, PyInstaller log and TOCs, manifests, codesign logs,
content audit and image SHA-256. A native/component inventory and corresponding-source download
verification will be collected separately. No LIC-02 flags are changed by this patch.

