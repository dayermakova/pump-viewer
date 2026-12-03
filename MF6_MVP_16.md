# MVP-15.1 / MVP-16 — local 0.10.0 beta stabilisation

Apply to the accepted MVP-11 tree `e28c53f` with overlays MVP-12 through MVP-15 already installed. No commit, release, upload, distribution, or notarization is performed by these scripts. All solver and GIS dependencies remain external/optional where applicable. Separate third-party licence clearance is required before distributing a binary.

## Shell compatibility

All ten pre-existing `run_mvp*_checks.sh` scripts (06–15) were reviewed. Five scripts had array expansions guarded in this overlay (09, 10, 11, 12, 15). The Bash 3.2 idiom `${array[@]+"${array[@]}"}` supplies zero arguments for an empty array under `set -u` and preserves spaces and empty string arguments otherwise. There is no `mapfile`, `readarray` or associative array requirement. The regression runs with the installed Bash; on macOS invoke `/bin/bash` to test the system shell. No numerical diagnostics code changed. Early check scripts now honour `PV_MVP06_SKIP_FULL` through `PV_MVP11_SKIP_FULL` and the selected Qt platform. MODPATH real integration requires both mp7 and mf6.

## Apply and stage only intended source files

```sh
PATCH="$HOME/Downloads/PumpViewer_MF6-MVP-16.zip" # adjust to the actual downloaded file
unzip -o "$PATCH" -d .
python -m pip install -e '.[test]' --no-deps
python -m pip check
git diff --check
# Review the complete existing MVP-12–16 worktree before staging.
git status --short
git diff --stat
# The existing public-source verifier requires all intended changes indexed.
# From the dedicated clean MVP checkout only, after reviewing the diff:
git add -A
# Do not commit or push.
```

Keep the downloaded ZIP outside the source checkout or exclude it from staging. Do not stage model data, logs, build products, or unrelated files. The orchestrator does not stage files automatically.

## Linux

With MF6 6.8.2 and MP7 available, and no MF2005:

```sh
export PV_MF6_EXE="$(command -v mf6)"
export PV_MP7_EXE="$(command -v mp7 || command -v mpath7)"
export QT_QPA_PLATFORM=offscreen
bash scripts/run_mvp16_checks.sh --require-mf6 --require-mp7 \
  --output "$(mktemp -d)/acceptance"
```

GIS environment with the real mm4 project:

```sh
PV_MVP12_REQUIRE_GIS=1 PV_MVP12_RSS=1 \
  bash scripts/run_mvp16_checks.sh --require-mf6 --require-mp7 \
  --pmwin "$PROJECT" --output "$(mktemp -d)/acceptance"
```

`--pmwin` is the optional mm4 regression, not a generic arbitrary-model analytic check: grid, 180 times and last discrepancy are asserted by the existing MVP-15 checker. The project is read only. The new stage runner prints and saves `summary.md` and `summary.json` plus one log per stage; independent stages continue after a failure, and the final exit code is nonzero if any required stage failed. Previous scripts still use their own evidence directories printed in logs. Source checks cover MVP-01–05 tests plus actual TWRI/transient/plume exports when mf6 is present; MVP-06–11 dedicated scripts; chained MVP-12–15; all GUI tests; standalone dialog, main-window and concentration smoke; full pytest once. Targeted suites overlap deliberately. Source-policy requires a staged, reviewed Git worktree. As of MVP-16.1 a copied source tree with no root .git marker is explicitly marked SKIP; a present but invalid Git checkout still fails. Source policy must be verified in the canonical checkout before release. Optional real solver and app omissions are marked SKIP separately from test passes. Use `--require-mf6`, `--require-mp7` and `--require-app` to fail on missing mandatory resources for the chosen gate. `PV_MVP12_REQUIRE_GIS=1` requires all three GIS packages.

Expected Linux full pytest after MVP-16.1 with unchanged environment: 735 passed / 27 skipped / 0 failed without GIS, 738 / 24 / 0 with GIS. Four new tests. The baseline reported after MVP-15 was 731/27/0 and 734/24/0. Linux does not build the macOS app.

## macOS (native Apple Silicon; no GIS, mf6 or mf2005)

In a logged-in GUI session:

```sh
unset PV_MF6_EXE PV_MF2005_EXE PV_MP7_EXE
export QT_QPA_PLATFORM=cocoa
# First verify the exact Bash regression using Apple's system Bash.
PV_MVP15_SKIP_FULL=1 /bin/bash scripts/run_mvp15_checks.sh
# Then build and verify a local app (no DMG, no notarization, no publication).
python -m pip install -r build/requirements-build.txt
/bin/bash scripts/build_mvp16_mac.sh
```

The build script uses a fresh temporary work/dist tree, leaves an existing installed app untouched, signs the resulting app ad-hoc (nested binaries are signed by PyInstaller), checks strict deep signature and arm64 architecture, and runs a frozen verifier using the actual executable. It prints `APP=...` on success. For an optional GIS-enabled local build install the extras and set `PV_BUILD_GIS=1`; the verifier then requires their imports. Default build excludes optional GIS modules and should show 3 SKIP imports, while native GeoJSON/PNG remains available. Optional GIS redistribution has not been cleared. The build path does not generate a release manifest, DMG or notarization ticket, and does not replace the existing release packaging/licensing workflow.

```sh
APP="/path/to/local/PumpViewer.app" # use APP printed by the build script
QT_QPA_PLATFORM=cocoa /bin/bash scripts/run_mvp16_checks.sh \
  --app "$APP" --require-app --output "$(mktemp -d)/acceptance"
```

The full runner does not require solver on Mac unless explicitly requested; real MF6 stages and real MP7 are marked SKIP, with applicable unit tests still run. It does not mark missing solvers as successful calculations. Expected targeted results from the unchanged no-GIS/no-solver stack: GIS 23/9/0, reports 9/2/0, runner 24/3/0, diagnostics 12/2/0, stabilisation regression 4/0/0. Cycle 16 supplied a full Mac baseline of 704 passed, 51 skipped and 3 failed, excluding four stabilisation tests. With these three failures corrected and four tests included, the unchanged Mac environment targets 711 passed, 51 skipped, 0 failed. Both platforms target 762 test outcomes. All required GUI/build checks must PASS. A missing Qt/VTK/pytest-qt environment is not a GUI acceptance pass.

Frozen check verifies bundle identity/version/minimum OS/foreground metadata, arm64, strict ad-hoc signature, required imports, ten custom dialogs (nine feature dialogs and load progress), main GUI and linked concentration GUI, animation-export dialog screenshot, all ten existing subcommand help paths, and PMWIN report/diagnostics/contour exports. No external solver is needed for this fixture. Native GUI smoke checks startup, visibility, first-frame readiness, screenshots and closing; deeper behavior is covered by targeted pytest. Native file chooser/message box UI is not independently automated. Optional additional real-model frozen smoke with solved TWRI/transient cases (generated on Linux and copied to Mac) remains available via `scripts/verify_mf6_app.py --app "$APP" --demos DEMO_ROOT --output NEW_DIR`.

## Standalone checks

```sh
python -m pytest -q -rs tests/test_release_stabilization.py
python -m pump_viewer release-smoke --windows --output /tmp/pv-dialog-smoke/smoke.json
python scripts/verify_mvp16_app.py --app "$APP" --output "$(mktemp -d)/frozen"
```

Inspect screenshots before declaring the candidate ready. Headless Bash/static checks do not prove native window rendering, frozen dependency discovery or macOS Bash 3.2 runtime behavior. The source verifier is not licence clearance. No publication is authorised by a green result.
