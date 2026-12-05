# Scientific assumptions — Pump Viewer 0.10.0 beta

Pump Viewer displays results computed by MODFLOW (and, experimentally, MT3DMS / IBS-SUB-SWT). It
does not solve flow, transport or deformation. Everything below describes how stored results are
interpreted for display and export.

## Heads and time
- Heads are shown exactly as stored (float32/float64), in model length units (mm4: metres).
- Only saved time steps are displayed; TOTIM is the stored value. Playback never interpolates.

## Drawdown Δh
- **Δh = selected reference head − current head**, cell by cell, same layer, in model units. Positive Δh = lowering relative to that reference.
- In the structured PMWIN GUI the initial relative reference is the first saved head state. It is not assumed to be natural background. The Analysis menu permits explicit selection of STRT (BAS/BAS6/IC), a saved frame in a declared steady period, any exact saved frame, or an external reference file. STRT is never substituted implicitly. A steady input declaration alone does not establish pre-pumping conditions; the verified mm4 conflicting SS flag is not offered as a steady reference.
- An external NPZ `natural_heads` array or a one-frame binary HEAD file must correspond to the same grid and units; external files do not independently certify their physical provenance. CLI drawdown uses an explicit `--baseline`.
- Pairing of pumping and baseline steps is explicit (steady baseline frame or index-to-index map).
- No smoothing, clipping or unit conversion is applied to Δh values; colour scales do not change values.
- Negative Δh (local rise) is shown as such.

## QC masks
A cell is excluded from maps, statistics, scales and exports when it is inactive (IBOUND = 0),
dry (HDRY, e.g. −1e30), no-flow (HNOFLO, e.g. −999.99), non-finite, or missing in either scenario.
Only markers confirmed by the model files are used; values are never guessed from their magnitude.
The number of masked cells is reported in the cell panel and in export JSON.

## Colour scales
Default: per layer over all saved times (stable during playback). Alternatives: global (all layers),
manual, robust central percentile. The scope is stated in the colour-bar title and in JSON
(`color_scale.strategy`). Scales affect colours only.

## Water budget (CBC / listing)
- Entire domain: listing-file budget when present, otherwise CBC; layers and zones: CBC.
- Inflow, outflow and discrepancy (%) are shown as stored/derived from stored terms; nothing is rebalanced.

## Pathlines and particles
- Frozen-field, cell-face streamline tracing (Pollock-type): face fluxes from CBC at one saved step
  (the reference TOTIM) are interpolated linearly inside each cell; the path is integrated
  analytically to the next face. Not MODPATH, not transient tracking.
- Saturated thickness is used only for layers confirmed convertible; otherwise full cell thickness.
- HFB barriers are respected (lines never cross a barrier face); drains act as sinks.
- Travel time = distance / (Darcy flux / effective porosity): scaling porosity from 0.25 to 0.30
  multiplies travel times by exactly 1.2 (verified on mm4).
- Porosity source priority: user override → project porosity file → assumed default 0.25
  (always labelled "Assumed default" when used). Porosity is dimensionless.
- Animated particles move along these frozen pathlines; *illustrative* speed is visual, *estimated*
  uses the computed travel times. Neither is a transport simulation.

## Vertical exaggeration (VE) and visual presets
VE, cut-away, opacity, Scientific/Presentation style, particle thinning and camera only change the
picture. Verified on the reference model in the RC regression: identical cell time series at VE 1,
10, 20 and 40, and export JSON values that differ only in `vertical_exaggeration` at VE 1, 10 and 20.

## Experimental results
MT3DMS UCN concentrations and IBS/SUB/SWT compaction/subsidence are read as stored, with their own
time axes, in source units (compaction/subsidence may be displayed in mm). Sign conventions and
accumulation type cannot be confirmed without real files; these views are marked EXPERIMENTAL.
