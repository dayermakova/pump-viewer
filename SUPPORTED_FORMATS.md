# Supported formats — Pump Viewer 0.10.0 beta

Pump Viewer reads model **results**; it never writes into model folders.

## Model projects

| Input | Option | Notes |
| --- | --- | --- |
| PMWIN project folder (MODFLOW-88/96 style: `discret.dat`, BAS, BCF/LPF, DRN, HFB, …) | `--pmwin DIR` | grid, layer tops/bottoms, IBOUND, drains, HFB and observation files are read from the project |
| MODFLOW-2005 / MODFLOW-NWT (`.nam` + packages, via flopy 3.12) | `--modflow NAM|DIR` | supported within the verified variants (structured DIS grid) |
| Natural baseline | `--baseline` | NPZ with `natural_heads` (float, NLAY×NROW×NCOL) or a one-frame binary HEAD file |

## Binary heads (`*.hds`, `heads.dat`, `*.bin`)

Standard structured MODFLOW HEAD records (`KSTP KPER PERTIM TOTIM TEXT NCOL NROW ILAY` + data):

- single (float32) or double (float64) precision, little- or big-endian;
- three record layouts: unmarked (stream), one Fortran record around header and data, separate
  Fortran records for header and data (signed 32-bit markers, same byte order as the data);
- the layout is detected strictly; if more than one interpretation is valid the file is rejected
  as ambiguous instead of guessed;
- TOTIM values are used exactly as stored; only saved steps are shown.

## Cell-by-cell budget (CBC)

Classic structured MODFLOW budget files, full or compact (IMETH 0–5): `FLOW RIGHT/FRONT/LOWER FACE`,
`CONSTANT HEAD`, `DRAINS`, `WELLS`, `STORAGE`, … Used for layer/zone budgets and as face fluxes for
pathlines. For the entire domain the listing-file budget takes precedence when a listing file is present.

## Effective porosity

| Source | Status |
| --- | --- |
| PMWIN text (ASCII) porosity matrices per layer (`NCOL NROW` + values) | supported (static, dimensionless) |
| `--particle-porosity-file` (same ASCII format) | supported (user override) |
| Scalar user override (GUI / `--particle-porosity`) | supported |
| Binary PMWIN `.POR` | **not supported** (no verified decoder) |

## Other results

| Input | Status |
| --- | --- |
| PMWIN observation files (points, coordinates) | supported; modelled series where heads exist |
| MT3DMS `*.UCN` concentrations (+ BTN ICBUND) | **experimental** — verified on synthetic files only |
| IBS / SUB / SWT binary compaction and subsidence | **experimental** — verified on synthetic files only; formatted (text) output is not read |

## Exports

PNG (map, 3D, section, budget, pathlines, time series), CSV (budget, time series, observations),
MP4 (H.264 via external FFmpeg), GIF (one global 255-colour palette), PNG sequence; each with a JSON sidecar.

## Scientific support matrix (0.10.0 beta)

| Capability | Status in 0.10.0 beta |
| --- | --- |
| PMWIN Head | Supported |
| MODFLOW-2005 / NWT | Supported within the verified variants |
| MODFLOW 6 GWF/DIS | Beta: saved heads, explicit metric grid and whole-domain CBC |
| Drawdown | Supported |
| CBC / listing water budget | Supported |
| Observations | Supported — coordinates and modelled series |
| Unconfirmed PMWIN measurement blocks | Limited |
| MT3DMS UCN | Experimental |
| Compaction | Experimental |
| Subsidence | Experimental |
| Text effective porosity | Supported |
| Binary `.POR` | Not supported |
| Frozen-field particle tracing | Supported with assumptions (see SCIENTIFIC_ASSUMPTIONS.md) |
| Transient particle tracking | Not supported |
| Camera orbit | Supported |
| MP4 | Supported when an FFmpeg encoder is available |
| GIF / PNG sequence | Supported |

Pump Viewer is a post-processor of modelling results. It does not replace MODFLOW, MT3DMS or a
soil-deformation solver and does not compute concentrations or settlements itself.

### MODFLOW 6 (0.10.0 beta, verified on two small solver models)

Single GWF structured DIS, explicit metres, known TDIS units; saved HEAD and
whole-model CBC terms via `--modflow mfsim.nam`. No DISU, ATS, other coupled
models, advanced packages or MF6 particle tracking. Separate saved-rate zone budgets are provided by MVP-08; see below.
See [MF6_MVP_01.md](MF6_MVP_01.md) for the acceptance procedure and limitations.

### MF6 GWT (MVP-04, candidate)

One GWF + one GWT with matching DIS grids and GWF6-GWT6 exchange; saved concentrations with their own time axis, model mass/volume units, no mass budget. MVP-05 solver, concentration exports and direct Mac GUI startup passed in reported acceptance; a full-suite linked-window teardown regression is addressed by MVP-06 and awaits verification. [MVP-04 instructions](MF6_MVP_04.md).

### MF6 scenario comparison (MVP-06, local candidate)

Compare B minus A for saved head, explicit-baseline drawdown, or GWT concentration on matching DIS grids. No resampling; common saved TOTIM only. Map PNG + JSON, cellwise statistics, and independent comparison dialog. See [MVP-06 instructions](MF6_MVP_06.md).

### Zone Budget (MVP-08, local candidate)

Structured MF6 GWF DIS with matching GRB + CBC; classic PMWIN/MF2005 CBC with basic supported terms and directional faces. Requires readable heads and model grid. Zone IDs from integer NPY, complete indexed CSV or supported text arrays. Rates at saved CBC TOTIM only; no cumulative volumes or solute mass balance. See [MF6_MVP_08.md](MF6_MVP_08.md).

### DISV (MVP-09 local candidate)

Separate native polygon path, `pump-viewer disv`, and explicit `--disv` mode
for compare/calibrate/zonebudget. Requires calculated single GWF DISV, matching
GRB, metric geometry, convex nondegenerate cells (collinear edge vertices allowed),
known saved times, optionally one matching GWT. Head/UCN indexed by native
(layer,cell2d). Drawdown reference is a matching DISV model at an explicit saved
time (or its sole frame). World/model XY includes origin and rotation; no CRS
reprojection. Zone NPY shape (NLAY,NCPL), CSV layer,cell2d,zone; measured CSV
id,layer,cell2d,totim,observed. See [MF6_MVP_09.md](MF6_MVP_09.md).

### MODPATH 7 (MVP-10)

ASCII pathline, endpoint and timeseries outputs; optional MF6 DIS/DISV grid overlays, particle group/status filtering, travel-time markers and sampled contributing cells. See [MF6_MVP_10.md](MF6_MVP_10.md). Not continuous capture-zone delineation; no bundled solver.

## GIS (MVP-12)

DIS/DISV/PMWIN cell-centred head, drawdown and concentration maps with approximate contours; GeoJSON vector import/export, optional Shapefile and GeoTIFF. Model CRS is not guessed; unknown CRS remains local. See [MVP-12](MF6_MVP_12.md).

Structured DIS head and fixed-reference drawdown export: VTU/PVD. See [VTK Core](VTK_CORE.md); DISV/DISU and transport exports are not included.
