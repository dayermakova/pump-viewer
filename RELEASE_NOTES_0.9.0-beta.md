# Pump Viewer 0.9.0 beta

**Release type:** beta / prerelease
**Source base:** `af903bd`
**Repository:** https://github.com/dayermakova/pump-viewer

## Overview

First public beta of Pump Viewer with the application source released under MIT.
The initial release is source-only. The planned packaged target is macOS 26+ Apple Silicon (arm64); the binary requires separate clearance.

## Included workflows

- PMWIN and supported MODFLOW-2005/NWT post-processing.
- Head and drawdown visualization in 2D, 3D and vertical sections.
- Selected-cell inspection and time series.
- Supported budget and frozen-field particle pathline workflows.
- Experimental MT3DMS concentration and deformation workflows.

## Known issues and limitations

- macOS 26+ arm64 only; no Windows build.
- Ad-hoc signing only; no Developer ID signature or Apple notarization.
- FFmpeg is not bundled; MP4 requires external FFmpeg with `libx264`.
- Native binary PMWIN `.POR` is unsupported.
- Some observation and deformation variants are unsupported.
- MT3DMS and deformation workflows are experimental.
- Particle trajectories use a frozen flow field, not transient tracking.
- 11 Linux UI tests require GLX and fail in headless/no-GLX environments.
- PySide6 6.12.0 security review outcome: `ACCEPT_6_12_0_CONDITIONAL`.
- Qt/PySide6 and native dependency binary-license clearance remains separate from
  the MIT source-code release.

## Licensing

Pump Viewer source: MIT, Copyright (c) 2026 Daria Ermakova. Third-party
components retain their own licenses. See `THIRD_PARTY_NOTICES`.

The source-code MIT release does not itself certify that the macOS binary has
completed all Qt LGPL and native-library redistribution requirements.
