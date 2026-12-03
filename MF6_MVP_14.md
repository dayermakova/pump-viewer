# MVP-13.1 + MVP-14 — local only

Base: e28c53f + MVP-12 + MVP-13. No version bump or publication.

## Apply and verify

```bash
unzip -o ~/Downloads/PumpViewer_MF6-MVP-14.zip -d .
python -m pip install -e '.[test]' --no-deps
python -m pip check
git diff --check
export QT_QPA_PLATFORM=offscreen
export PV_MF6_EXE="$(command -v mf6)"
bash scripts/run_mvp14_checks.sh
```

With optional GIS dependencies and real PMWIN benchmark:

```bash
PV_MVP12_REQUIRE_GIS=1 PV_MVP12_RSS=1 bash scripts/run_mvp14_checks.sh "$PROJECT"
```

To check only the previously existing tests after the enum fix, run
`python -m pytest -q -rs --ignore=tests/io/runner --ignore=tests/ui/test_mvp14_gui.py`.
Expect 691/26/0 without GIS; 694/23/0 with GIS, if all other conditions remain unchanged.
The combined suite adds 27 cases: 20 solver-independent tests, 2 real MF6 tests,
1 optional real MF2005 test, and 4 GUI tests. On Linux with MF6 but without MF2005:
717 passed / 27 skipped / 0 failed (no GIS), 720/24/0 (with GIS).
The new targeted suite is 26 passed / 1 skipped. Counts assume the same previous skips.

Mac with PySide6 but without GIS and solvers:

```bash
unset PV_MF6_EXE PV_MF2005_EXE
QT_QPA_PLATFORM=cocoa PV_MVP14_SKIP_FULL=1 bash scripts/run_mvp14_checks.sh
```

Expected previous GIS: 23 passed / 9 skipped; previous report: 9 passed / 2 skipped;
combined previous targeted: 32/11/0. New runner+GUI: 24 passed / 3 skipped.
The exact full-suite Mac count depends on other optional models and solver availability.
The Mac script skips real solver demos; use previously calculated models for manual GIS/Report preview.
For a real local run install/select the correct solver first; no solver is bundled.

## Run options

```bash
pump-viewer run --modflow model/mfsim.nam --exe mf6 --work-root ./runs
pump-viewer run --modflow model/mfsim.nam --exe mf6 --work-root ./runs --gui
pump-viewer run --modflow model/mfsim.nam --exe mf6 --work-root ./runs --open
pump-viewer run --pmwin exported-model --namefile flow.nam --exe mf2005 --work-root ./runs
pump-viewer run --gui
```

GUI starts only when Start calculation is clicked. Open results is selected by default;
CLI only opens a viewer with `--open`. The same executable is used when frozen, with independent PyInstaller bootloader environment.
A run produces `pv-run-*/model/`, `solver.log`, `run.json`, `convergence.png`.
Exit 0 = solver reported normal termination and fresh nonempty configured HEAD;
2 = failure or invalid inputs; 130 = cancellation. The viewer performs its own
format and numerical checks on opening. A normal termination is not scientific validation.

## Scope and safeguards

- Trusted local MODFLOW executables only. No shell is used. This is not a sandbox
  against a malicious executable or arbitrary unsupported solver input syntax.
- Complete model directory is copied; regular-file symlinks are materialized and
  hardlinks are broken. Directory symlinks and special files are rejected. The run
  directory must be outside the source directory. Do not edit the source while copying.
  A complete directory copy needs sufficient free disk space. CLI defaults to the OS
  temporary directory; choose --work-root for persistent runs.
- Declared NAM, FILEIN, FILEOUT, OPEN/CLOSE and classic EXTERNAL references are inspected.
  Absolute paths, parent traversal and non-portable paths are rejected. Nested model
  NAM / IMS paths, ATS, DISU, multi-GWF and MF6 CONTINUE are outside this MVP.
- MF6 DIS/DISV one GWF, optional one GWT. For MODFLOW-2005, a standard runnable
  namefile with DIS/BAS6/OC and binary HEAD is needed. Native PMWIN-only inputs or
  result-only directories are not runnable by mf2005. No NWT solver support here.
  Ambiguous existing binary DATA files must have an explicit OLD/REPLACE role or
  be exported cleanly. The runner does not silently delete ambiguous inputs.
- Existing declared output files are removed only in the working copy. A success
  marker without a fresh HEAD is a failure. Unclassified stale classic budget/listing
  files disable auto-opening rather than mixing them with new heads.
- MF6 IMS outer CSV diagnostics are enabled in the copy only if missing. The plotted
  metric is absolute maximum dependent-variable change per outer iteration, NOT a
  flow residual. Classic listings provide reported iteration counts by step if printed;
  if missing, the chart says no diagnostic records. Solver buffering can delay live data.
- Cancellation requests terminate the solver process group on Linux/macOS, escalating
  to SIGKILL after 2 seconds if necessary. Partial runs are kept with cancelled status.
  The GUI does not open cancelled/failed results. Source files are not changed.
  Forced application termination (e.g. SIGKILL) is not a supported cancellation method.
- No new mandatory dependencies. Matplotlib Agg creates charts in the worker.

## Evidence

`run_mvp14_checks.sh` reruns MVP-12/13 export acceptance when mf6 is present,
then runs the transient through the actual CLI and verifies 11 saved states against
FloPy, original hashes and mtimes, log and convergence PNG. Use
`PV_MVP14_SKIP_PREVIOUS=1` to omit the expensive GIS/PDF regression and generate
only the solved source demos for the runner. `PV_MVP14_SKIP_FULL=1` omits full pytest.
