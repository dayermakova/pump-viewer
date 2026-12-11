# Known limitations — Pump Viewer 1.0.0

## Platform and distribution
- Published DMG: macOS 26+ Apple Silicon (arm64). Linux source workflows are available; no packaged Linux binary.
- No Windows build is available.
- The macOS application is ad-hoc signed; no Developer ID signature and no Apple notarization. Gatekeeper may warn or block launch.
- FFmpeg is not bundled. MP4 export requires an external FFmpeg with `libx264`; GIF and PNG sequence export do not.
- PySide6 6.12.0 security review: `ACCEPT_6_12_0_CONDITIONAL` (accepted conditional risk; not a fix).
- Qt/PySide6 LGPL compliance and full native dependency license reconciliation are separate prerequisites for binary redistribution.

## Input formats and scientific scope
- MF6: one GWF/DIS, explicit metres and supported TDIS units; saved heads and whole-domain CBC in the original budget panel. The separate MVP-08 Zone Budget dialog supports saved zonal rates. No DISU, ATS, other coupled models/advanced GWF packages, or MF6 particle tracking. A balanced saved CBC is not proof of complete budget output. Large-model performance is case-dependent; see the historical benchmarks and acceptance notes in the README and MF6_MVP_11.md.
- Structured drawdown references (first saved, explicit STRT, declared steady period, exact saved TOTIM, external heads) are not independently validated natural conditions. Conflicting steady declarations require independent confirmation. The new selector does not extend to DISV; reference-specific PDF/animation/export presentation still requires native acceptance.
- Native binary PMWIN `.POR` is unsupported.
- Some observation and deformation file variants are unsupported; see `SUPPORTED_FORMATS.md`.
- MT3DMS concentration workflow is experimental.
- Compaction/subsidence deformation workflow is experimental; validate independently.
- Particle pathlines use a frozen flow field at a reference time. They are not transient particle tracking and are not MODPATH.
- Pump Viewer is a post-processor; it does not implement a numerical solver. An optional runner can launch a separately installed trusted MODFLOW solver in an independent project copy.

## Test environment
- 11 Linux UI tests require a GLX display and fail in headless/no-GLX environments. This does not indicate a supported Linux desktop release.

## Engineering use
This research software requires independent validation. Independently verify all numerical and
visual results before using them in engineering, regulatory or production work.

### MF6 GWT (MVP-04, candidate)

One GWF + one GWT with matching DIS grids and GWF6-GWT6 exchange; saved concentrations with their own time axis, model mass/volume units, no mass budget. See the historical MVP-05 acceptance and release notes for tested workflows. [MVP-04 instructions](MF6_MVP_04.md).

- DISV MVP-09: separate dialog and CLI for convex polygon grids with matching GRB. No concave/self-intersecting polygons, DISU, resampling, automatic animation or large-model benchmark. Section is exact polygon intersection with cell-constant values; probe on a shared edge is rejected as ambiguous. The 3D mesh uses separate triangular wedges and does not imply interpolation or water-table geometry. See the historical MVP-09 acceptance for tested workflows.

VTK-specific limitations, including exact cell geometry, marker semantics, memory, local paths and confidentiality: [VTK Core](VTK_CORE.md).
