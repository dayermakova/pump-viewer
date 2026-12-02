# MVP-08 — Zone Budget (local candidate)

Base: published source archive 9dbe192 + MVP-01 through MVP-07 overlays,
corresponding to the reported local 5d784da tree. Version stays 0.10.0 beta.
No publication, version bump, dependency change or rebuild is required for Linux tests.

## Run

From the repository root at MVP-07, in the existing Python environment:

```bash
unzip -o ~/Downloads/PumpViewer_MF6-MVP-08.zip -d .
python -m pip install -e '.[test]' --no-deps
export PV_MF6_EXE="$(command -v mf6)"
git diff --check
bash scripts/run_mvp08_checks.sh
```

The script makes a fresh temporary directory, calculates a 4-cell analytic MF6
benchmark, exports twice (NPY and CSV zones), checks identical JSON and the analytic
rates, runs 18 targeted tests and the full suite. Two tests run actual MF6 (the
analytic fixture and a transient model). Target on the previously accepted stack:
18 targeted passed, full 583 passed / 23 skipped / 0 failed. These are targets,
not local results. Do not ignore a newly skipped solver or GUI test.

### Run individually

```bash
export PV_MF6_EXE="$(command -v mf6)"
D="$(mktemp -d)/zones"
python scripts/generate_mf6_zonebudget_demo.py --output "$D" --mf6 "$PV_MF6_EXE"
pump-viewer zonebudget --modflow "$D/mfsim.nam" --zones "$D/zones.npy" --totim 1 --export "$D/out"
QT_QPA_PLATFORM=offscreen python -m pytest -q tests/io/budget/test_mvp08_zonebudget.py tests/ui/test_mvp08_gui.py -rs
QT_QPA_PLATFORM=offscreen python -m pytest -q -rs
```

GUI in a real graphical session:

```bash
unset QT_QPA_PLATFORM
pump-viewer zonebudget --modflow "$D/mfsim.nam" --zones "$D/zones.csv" --totim 1 --gui
```

The main window also has a Zone Budget toolbar action. In its dialog select the
zone file and saved TOTIM, then Calculate / refresh. Tabs: Components, Transfers,
Totals, Chart. Export creates components.csv, transfers.csv, totals.csv,
zonebudget.json and zonebudget.png. For a rebuilt Mac app, use its executable
instead of `pump-viewer` with the same subcommand.

## Inputs

- MF6: `--modflow path/to/mfsim.nam`. Readable heads, OC CBC and matching DIS GRB
  from the same run are required. Default binary grid path is DIS filename +
  `.grb`; use `--grb PATH` for a non-default name. Geometry and active mask are
  checked, but matching dimensions/geometry alone cannot prove run provenance.
- MF2005/NWT: `--modflow path/to/model.nam`, using the existing adapter and one
  supported CBC. PMWIN: `--pmwin path/to/project` (existing dataset reader).
  Classic support is limited to basic source/sink terms and face-flow arrays;
  it is verified locally on the existing synthetic PMWIN CBC fixture, not an
  actual MODFLOW-2005 solver run or a real MM4 dataset.
- Zone input `.npy` integer array with exact `(nlay,nrow,ncol)` shape, or `.csv`
  with header `layer,row,column,zone` and exactly one row for every cell.
  CSV indices are 1-based; positive integers label zones. Zone 0 is unassigned
  active domain; inactive and MF6 pass-through cells must have ID 0.
  Existing supported text zone arrays are also accepted.
- `--totim` is a saved CBC time in model time units. Omit only for a single-step
  CBC. No temporal interpolation. This is a rate budget, not cumulative volume.

Example CSV for the analytic benchmark:

```csv
layer,row,column,zone
1,1,1,1
1,1,2,1
1,1,3,2
1,1,4,2
```

## Accounting

MF6 IA/JA defines the connectivity. FLOW-JA-FACE is signed into the row node.
Diagonal entries are residuals, not intercell flows; off-diagonal entries must
have reciprocal values. Each undirected connection is processed once. The
positive rate is recorded from donor zone to receiving zone. Same-zone flows
cancel. Crossings with zone 0 remain visible, but zone 0 has no budget summary.
External package rates are split before summation when CBC list records retain
their individual signs. Classic CBC uses right/front/lower face arrays and the
existing gross-term reader. Missing face arrays across an active zone boundary
and unsupported terms raise errors.

IN and OUT are positive magnitudes; net = IN - OUT. Percent discrepancy is
200*(IN-OUT)/(IN+OUT), or null for zero total throughput. Values are in model
volume/time units. Saved CBC completeness is not established by closure alone.
The control-volume convention retains constant-head cells in zones and uses the
saved boundary rates, rather than reconstructing gross constant-head exchange
from faces. Consequently this is not a claim of exact USGS ZoneBudget output
parity, especially for netted constant-head cell records. No cumulative volumes,
advanced package/exchange flow, mass budget, DISV/DISU or large-model benchmark.
The existing Water Budget panel remains domain-only for MF6; use the new dialog.

## Analytic answer

Confined 1x1x4 cells, 10 m long, 1 m wide, 10 m thick, K=1 m/day.
Fixed heads 8 m and 5 m at the first and fourth cell; steady solution is
8, 7, 6, 5 m. Q = K*A*(1 m / 10 m) = 1 m3/day. Zones 1 and 2 have two
cells each. Zone 1 receives 1 from CHD and sends 1 to zone 2; zone 2 receives
1 from zone 1 and sends 1 to CHD. Both zones IN=OUT=1, net approximately 0.
Tolerance 1e-7 m3/day. NPY and CSV results must match.

The transient test additionally checks storage and other external rates against
existing whole-domain budget aggregation at TOTIM 11; both zone nets must be
within 1e-5 model rate units. The classic synthetic PMWIN fixture verifies a
4 m3/day layer transfer and totals 10/10 and 4/4.

## Local verification

Python 3.13.5, NumPy 2.3.5: 107 passed, 26 skipped for budget/modflow/MF6.
New budget tests: 15 passed, 2 skipped (FloPy/mf6 unavailable). Qt GUI and solver
checks were not run locally. Local implementation is not declared fully accepted.
