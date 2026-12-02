# Pump Viewer 0.10.0 beta

Pump Viewer is a desktop post-processor for groundwater-model results. It reads
supported PMWIN, MODFLOW-2005/NWT and MODFLOW 6 GWF/DIS outputs and provides 2D maps, 3D layer views,
vertical sections, head/drawdown inspection, selected-cell values and supported
budget/particle workflows.

Pump Viewer does not run or replace MODFLOW, MT3DMS or a deformation solver. It
reads model results that those programs have already produced and does not modify
the source model files.

> **Beta software.** Validate results independently. Do not use this release as
> the sole basis for safety-critical, regulatory or production decisions.

## Platform support

- **Supported:** macOS 26 or later, Apple Silicon (arm64).
- **Not available:** Windows build.
- Linux source/test workflows are not a released desktop build.

The macOS app is ad-hoc signed. It does not have a Developer ID signature and
has not been notarized by Apple. Gatekeeper may warn or block the app on first
launch. Do not describe this build as notarized.

## MODFLOW 6 (new in 0.10.0 beta)

Open a calculated `mfsim.nam` via **Open MODFLOW 6** or `pump-viewer --modflow /path/to/mfsim.nam`. Supports one structured GWF/DIS model, explicit metres, saved heads and whole-model CBC terms. Drawdown requires an explicit baseline. DISU, ATS, other coupled models/advanced GWF packages and MF6 particles are not supported. Separate saved-rate zone budgets are available via Zone Budget (MVP-08). See [MF6 acceptance and limitations](MF6_MVP_01.md). Tested on TWRI and a small transient model with MF6 6.8.2 and FloPy 3.12.0.

**DISV (MVP-09 local candidate):** use Open MF6 DISV or `pump-viewer disv --modflow MODEL/mfsim.nam --gui`. Native convex polygons, GRB validation, saved heads/drawdown/GWT, line sections, point probe, scenario comparison, calibration and zonal rates. See [MF6_MVP_09.md](MF6_MVP_09.md). The structured viewer is unchanged.

## Main capabilities

- Head and drawdown (Δh) visualization for supported saved model time steps.
- 2D map, 3D model block and vertical sections.
- Selected-cell values and cell time series.
- Water-budget inspection for supported CBC/listing inputs.
- Frozen-field particle pathlines.
- GIF and PNG-sequence export; MP4 export when external FFmpeg is installed.
- Experimental MT3DMS concentration and deformation/compaction workflows.

## Known issues and beta limitations

1. **Platform:** only macOS 26+ on Apple Silicon (arm64) is supported. No Windows
   build is provided.
2. **Gatekeeper:** the app is ad-hoc signed, without Developer ID signing or
   Apple notarization. Gatekeeper warnings or launch blocks are possible.
3. **FFmpeg:** FFmpeg is not bundled. MP4 export requires a separately installed
   external FFmpeg executable with the H.264 `libx264` encoder. GIF and PNG
   sequence export do not require FFmpeg.
4. **PMWIN binary `.POR`:** the native binary PMWIN `.POR` format is not supported.
5. **Observation/deformation formats:** some observation and deformation file
   variants are not supported. Consult `SUPPORTED_FORMATS.md` before importing.
6. **MT3DMS:** concentration support is experimental; validate against an
   independent reference before relying on results.
7. **Deformation:** compaction/subsidence workflows are experimental. Some
   formatted IBS/SUB/SWT outputs and observation variants are not supported;
   verify the supported-format matrix.
8. **Particle tracking:** trajectories are calculated in a frozen flow field at
   one reference time. This is not transient particle tracking in a
   time-varying velocity field and is not MODPATH.
9. **Linux UI tests:** 11 UI tests require a GLX display and fail in Linux
   environments without GLX. This is a headless test-environment limitation;
   Linux is not a supported packaged desktop target.
10. **PySide6 6.12.0 / SEC-01:** the project accepted the review outcome
    `ACCEPT_6_12_0_CONDITIONAL`. This is a disclosed, conditionally accepted
    risk, not a claim that the issue has been fixed. Review the project's
    security record before deployment in sensitive environments.
11. **Third-party licensing:** bundled Qt/PySide6, VTK and native libraries
    retain their own licenses. The app's MIT license does not replace those
    obligations. See `THIRD_PARTY_NOTICES`. Binary redistribution is subject
    to completion of the Qt LGPL and native dependency clearance.

## Installation

The initial 0.9.0 beta release was source-only. This 0.10.0 beta is a local candidate, not a published release. A distributable macOS binary will be provided only after
its separate licensing and release checks are complete. Once available:

1. Download the macOS arm64 beta asset from GitHub Releases.
2. Open the DMG and move Pump Viewer to Applications.
3. Expect a Gatekeeper warning because the app is not notarized. Only proceed
   if you trust the source and have verified the release checksum.

## Documentation

- [User guide](USER_GUIDE.md)
- [CLI reference](CLI_REFERENCE.md)
- [Supported formats](SUPPORTED_FORMATS.md)
- [Scientific assumptions](SCIENTIFIC_ASSUMPTIONS.md)
- [Known limitations](KNOWN_LIMITATIONS.md)
- [Third-party notices](THIRD_PARTY_NOTICES.md)

## License

Pump Viewer application source code is distributed under the MIT License.
Copyright (c) 2026 Daria Ermakova. Third-party components remain under their
respective licenses; see [`THIRD_PARTY_NOTICES`](THIRD_PARTY_NOTICES).

### MF6 GWT (MVP-04, candidate)

One GWF + one GWT with matching DIS grids and GWF6-GWT6 exchange; saved concentrations with their own time axis, model mass/volume units, no mass budget. MVP-05 solver, concentration exports and direct Mac GUI startup passed in reported acceptance; a full-suite linked-window teardown regression is addressed by MVP-06 and awaits verification. [MVP-04 instructions](MF6_MVP_04.md).

### MF6 scenario comparison (MVP-06, local candidate)

Compare B minus A for saved head, explicit-baseline drawdown, or GWT concentration on matching DIS grids. No resampling; common saved TOTIM only. Map PNG + JSON, cellwise statistics, and independent comparison dialog. See [MVP-06 instructions](MF6_MVP_06.md).

### Zone Budget (MVP-08, local candidate)

Saved CBC rates by user-defined zones, directed inter-zone transfers, component and total IN/OUT tables, PNG/CSV/JSON exports. Supports MF6 DIS with its matching binary grid and basic classic CBC terms. See [MVP-08 instructions](MF6_MVP_08.md).

### MODPATH 7 particle tracks (local MVP-10)

Read ASCII MODPATH 7 outputs; inspect trajectories in 2D and interactive 3D, select groups and endpoint cells, and export sampled travel-time markers. See [MVP-10](MF6_MVP_10.md) for limitations and verification.

### Large-model development (MVP-11)

Indexed layer reads, bounded result caches, background DISV view preparation, display-only 3D LOD and synthetic benchmarks are documented in [MF6_MVP_11.md](MF6_MVP_11.md).
