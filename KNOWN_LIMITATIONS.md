# Known limitations — Pump Viewer 0.10.0 beta

## Platform and distribution
- macOS 26+ Apple Silicon (arm64) only.
- No Windows build is available.
- The macOS application is ad-hoc signed; no Developer ID signature and no Apple notarization. Gatekeeper may warn or block launch.
- FFmpeg is not bundled. MP4 export requires an external FFmpeg with `libx264`; GIF and PNG sequence export do not.
- PySide6 6.12.0 security review: `ACCEPT_6_12_0_CONDITIONAL` (accepted conditional risk; not a fix).
- Qt/PySide6 LGPL compliance and full native dependency license reconciliation are separate prerequisites for binary redistribution.

## Input formats and scientific scope
- MF6: one GWF/DIS, explicit metres and supported TDIS units; saved heads and whole-domain CBC only. No DISV/DISU, ATS, coupled/advanced packages, MF6 particle tracking or layer/zone budgets. A balanced saved CBC is not proof of complete budget output. Large models are not benchmarked.
- Native binary PMWIN `.POR` is unsupported.
- Some observation and deformation file variants are unsupported; see `SUPPORTED_FORMATS.md`.
- MT3DMS concentration workflow is experimental.
- Compaction/subsidence deformation workflow is experimental; validate independently.
- Particle pathlines use a frozen flow field at a reference time. They are not transient particle tracking and are not MODPATH.
- Pump Viewer is a post-processor; it does not run MODFLOW, MT3DMS or a deformation solver.

## Test environment
- 11 Linux UI tests require a GLX display and fail in headless/no-GLX environments. This does not indicate a supported Linux desktop release.

## Engineering use
This beta is for evaluation and feedback. Independently verify all numerical and
visual results before using them in engineering, regulatory or production work.
