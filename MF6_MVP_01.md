# MODFLOW 6 MVP — integration and acceptance (0.10.0 beta)

Base: 9dbe192, archive SHA-256 `71aa4f1a8264478fbf5eaf299c01b45dc841095f60d2202dd877e6321aba1012`.
MVP-01/02 were validated on Linux with FloPy 3.12.0 and MF6 6.8.2. MVP-03 sets the application version to 0.10.0 (beta channel). No solver or generated data is bundled.

## Linux x86_64 / Python 3.13

From the repository root, in the existing working environment:

```bash
python -m pip install -e '.[test]' 'flopy==3.12.0'
mkdir -p "$HOME/.local/bin"
python -c 'from flopy.utils import get_modflow; from pathlib import Path; get_modflow(Path.home()/".local/bin", subset="mf6")'
export PATH="$HOME/.local/bin:$PATH"
export PV_MF6_EXE="$(command -v mf6)"
file "$PV_MF6_EXE"
mf6 -v
python -c 'import flopy; print(flopy.__version__)'
```

The utility selects the native platform. Direct upstream URLs (no solver bundled):

https://github.com/MODFLOW-ORG/modflow6/releases

https://github.com/MODFLOW-ORG/executables/releases

https://flopy.readthedocs.io/en/latest/md/get_modflow.html

Use the existing PySide6/PyVista/VTK environment. Do not upgrade it merely for this patch.

## Generate and solve

```bash
python scripts/generate_mf6_demos.py --output /tmp/pv-mf6-mvp01 --mf6 "$PV_MF6_EXE"
python scripts/check_mf6_demo.py /tmp/pv-mf6-mvp01/twri/mfsim.nam
python scripts/check_mf6_demo.py /tmp/pv-mf6-mvp01/transient/mfsim.nam
```

Use a new output directory each run; generator refuses overwrites. Add `--write-only` to write inputs without running the solver. TWRI is an independently implemented metric equivalent of the USGS physical setup, not a byte-identical copy of the official feet/seconds example. Parameters: 5 layers, 15x15, one steady step. Transient: 2 layers, 10x12, a steady no-pumping reference then 10 pumping steps; two inactive cells. Both save all heads and CBC records. The transient generator saves `baseline.npz` from the first solved state, not IC/STRT.

USGS reference:

https://raw.githubusercontent.com/MODFLOW-ORG/modflow6-examples/develop/scripts/ex-gwf-twri.py

https://modflow6-examples.readthedocs.io/en/develop/_examples/ex-gwf-twri.html

## Tests

```bash
QT_QPA_PLATFORM=offscreen python -m pytest -q tests/io/mf6 -rs
QT_QPA_PLATFORM=offscreen python -m pytest -q tests/io/modflow tests/io/budget -rs
QT_QPA_PLATFORM=offscreen python -m pytest -q -rs
```

`PV_MF6_EXE` enables two real solver tests (must not skip). They compare all heads to FloPy and CBC total in/out to the independently printed model listing. For GUI tests requiring GLX, use an existing working X/GLX environment; offscreen cannot substitute for all GUI acceptance tests. Keep all logs.

## CLI and GUI

```bash
pump-viewer --modflow /tmp/pv-mf6-mvp01/twri/mfsim.nam --section-row 8 --section-stats
pump-viewer --modflow /tmp/pv-mf6-mvp01/transient/mfsim.nam --totim 11 --export-budget-csv /tmp/pv-mf6-budget.csv
pump-viewer --modflow /tmp/pv-mf6-mvp01/transient/mfsim.nam --baseline /tmp/pv-mf6-mvp01/transient/baseline.npz --mode drawdown --totim 11
```

Or launch `pump-viewer` in a graphical session, toolbar **Open MODFLOW 6**, select `mfsim.nam`, then optionally select `baseline.npz` (Cancel for heads only). Test map, block, section, time step slider, playback, Water budget, CSV export and reference drawdown. TWRI uses seconds, transient uses days. No automatic assumption that an arbitrary first saved head is a natural baseline.

## MVP boundaries

- One GWF simulation, structured DIS, explicit METERS and known TDIS time units. Original feet TWRI is rejected because existing UI labels metres; SI demo is equivalent in physical units. No DISV/DISU, coupled models, ATS, advanced packages or solving from viewer.
- Standard binary heads use existing strict disk-backed reader, with indexed validation rather than full-frame materialisation. Background global-scale scans in the existing UI still read saved frames; peak memory is not benchmarked here. Concurrent seeks are serialized for MF6.
- IDOMAIN=0 and -1 masked; positive active. Constant-head status is not inferred from IDOMAIN. MF6 markers ±1e30 preserved. DRN/HFB overlays and particles unsupported.
- Budget path follows OC; missing CBC leaves heads usable. Whole-model saved CBC terms only; no layer/zone budget and no comparison to listing during ordinary import. Partial save configuration can omit flows. Unknown CBC labels fail closed; FLOW-JA-FACE, DATA-SPDIS, DATA-SAT excluded. Cumulative/period volumes use the existing complete-step guard. No file modifications.
- Model inputs are parsed through FloPy, with lazy IO; package/external-file provenance is not an exhaustive audit. Models with unsupported package semantics are rejected rather than approximated.

## Cycle 2 evidence (before MVP-03)

- TWRI: 1,125 cells, one saved frame; open 0.514 s; CBC index 3.19 ms.
- Transient: 240 cells, 11 saved frames; open 0.463 s; CBC index 7.97 ms.
- Real solver tests: 14 passed in the MF6 test directory; full suite 508 passed, 23 skipped, 0 failed. Saved CBC rates compared to solver listings. Offscreen CLI exports and GUI startup passed; nine image exports recorded. These measurements do not establish large-model or native macOS GUI performance.
- MVP-03 must be re-tested before local acceptance. See `MF6_MVP_03.md` for commands. No publication or distribution is authorized by this test result.
