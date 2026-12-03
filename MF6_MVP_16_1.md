# MVP-16.1 — stabilisation only

Apply this overlay to the current MVP-16 tree (e28c53f + MVP-12–16). No feature, dependency, solver, scientific calculation, version or release-channel changes. No commit, push, publication or notarization.

## Corrections

1. The four MVP-16 tests now live in `tests/test_release_stabilization.py`, outside the directory excluded by pytest's default `norecursedirs`. The old file is a compatibility entry point for explicit build-test runs. The default full suite collects the four tests, not the entire historically excluded build suite. The acceptance orchestrator also runs the four explicitly as an independent stage.
2. In a source copy without a root `.git` marker, `source-policy` reports SKIP with a reason in both summaries. The strict Git index verifier is unchanged and remains mandatory in the canonical checkout. A broken or inaccessible `.git` is not treated as an exported source copy.
3. Root test configuration chooses Cocoa on macOS and offscreen Qt on Linux before any QApplication can be created, preserving an explicit caller setting. The GWT export test no longer forces offscreen and checks the actual Cocoa platform on Mac. The two rendering tests remain unchanged: they must really render and measure labels, not xfail or skip.
4. Runner cancellation attempts SIGTERM and SIGKILL for its private process group, falls back to signalling the owned Popen child if group signalling is denied, uses bounded waits, and avoids a second cleanup attempt after cancellation. Permission failure for descendant termination is reported in `cleanup_warning` in run.json, CLI output and the GUI. A solver that cannot be stopped is reported as failed, never opened as a successful run. Existing real descendant escalation test remains; the cancellation regression also simulates EPERM for all group signals. An OS refusal to signal a process group cannot be treated as proof that all descendants stopped.

## Apply

```sh
unzip -o "$HOME/Downloads/PumpViewer_MF6-MVP-16.1.zip" -d .
python -m pip install -e '.[test]' --no-deps
python -m pip check
```

In the canonical Linux Git checkout only, inspect `git diff --check`, `git status --short`, `git diff HEAD --stat`, then stage the intended source files with `git add -A`. Do not add models, logs, archives or build outputs. No Git initialization needed on Mac.

## Linux

```sh
export PV_MF6_EXE="$(command -v mf6)"
export PV_MP7_EXE="$(command -v mp7 || command -v mpath7)"
export QT_QPA_PLATFORM=offscreen
python -m pytest --collect-only -q
bash scripts/run_mvp16_checks.sh --require-mf6 --require-mp7 \
  --output "$(mktemp -d)/acceptance"
```

For GIS and the unchanged mm4 fixture:

```sh
PV_MVP12_REQUIRE_GIS=1 PV_MVP12_RSS=1 \
  bash scripts/run_mvp16_checks.sh --require-mf6 --require-mp7 \
  --pmwin "$PROJECT" --output "$(mktemp -d)/acceptance"
```

Without GIS: 735 passed, 27 skipped, 0 failed. With GIS: 738 passed, 24 skipped, 0 failed. `source-policy` PASS and `MVP16-tests` 4 passed.

## macOS (same environment as cycle 16, no GIS / mf6 / mf2005)

In the logged-in Cocoa session:

```sh
unset PV_MF6_EXE PV_MF2005_EXE PV_MP7_EXE
export QT_QPA_PLATFORM=cocoa
python -m pytest -q -rs tests/io/mf6/test_mvp05.py tests/io/runner/test_mvp14_runner.py \
  tests/ui/test_gate2.py tests/ui/test_v1_stage1.py tests/test_release_stabilization.py
python -m pytest -q -rs
```

The full suite must be 711 passed, 51 skipped, 0 failed (762 total). This is derived from the exact cycle 16 baseline 704/51/3 plus four collected tests; it assumes the same optional fixtures and external solver availability. `GUI-regression` remains 138/4/0. `MVP16-tests` is 4/0/0; runner+GUI 24/3/0; GIS 23/9/0; PDF 9/2/0; Diagnostics 12/2/0.

The existing candidate was built before the runner fix and is not the final MVP-16.1 binary. Rebuild and recheck in the native graphical session:

```sh
/bin/bash scripts/build_mvp16_mac.sh
# Set APP to the NEW path printed by the successful build, not the old installed app.
QT_QPA_PLATFORM=cocoa /bin/bash scripts/run_mvp16_checks.sh \
  --app "$APP" --require-app --output "$(mktemp -d)/acceptance"
```

Expected exit 0, `source-policy` SKIP with explicit reason in this non-Git copy, frozen-app PASS, all 13 window smoke checks PASS, arm64/ad-hoc. No publication. No modification of installed app. No additional pytest cases: four previously excluded tests are now collected, and existing tests gain regression assertions. Full Mac/OpenGL and real-solver results must still be verified on the target stack.
