# Pump Viewer 1.0.0

Open-source desktop post-processing and visualization for groundwater models, developed by Daria Ermakova.

[Project website](https://dayermakova.github.io/pump-viewer/) · [Release 1.0.0](https://github.com/dayermakova/pump-viewer/releases/tag/v1.0.0) · [Download macOS DMG](https://github.com/dayermakova/pump-viewer/releases/download/v1.0.0/PumpViewer-1.0.0-macos-arm64.dmg) · [Report an issue](https://github.com/dayermakova/pump-viewer/issues) · [Русский README](README.ru.md)

[![Pump Viewer demo: sample MODFLOW model](docs/assets/demo/pump-viewer-1.0.0-demo-poster.jpg)](https://dayermakova.github.io/pump-viewer/#demo)

[Watch the demo (27.6 s, silent)](https://dayermakova.github.io/pump-viewer/#demo) — sample MODFLOW model: evolving drawdown and a 3D flyover.

![Pump Viewer: mm4 head map and 3D model](docs/assets/screenshot-main.png)

Pump Viewer reads calculated PMWIN, supported MODFLOW-2005/NWT and MODFLOW 6 results. It provides visual inspection, engineering analysis and reporting without requiring a new simulation. An optional runner can launch a separately installed, trusted solver in an independent working copy; no solver is bundled.

**Version 1.0.0 · released 5 December 2026.** [Download the macOS arm64 DMG](https://github.com/dayermakova/pump-viewer/releases/download/v1.0.0/PumpViewer-1.0.0-macos-arm64.dmg) (217.7 MB; macOS 26+ on Apple Silicon), or install from source on macOS/Linux. Validate numerical results independently before relying on them for engineering or regulatory decisions.

The screenshot above is from the historical 0.10.x mm4 acceptance run; it illustrates the workflow, not a new screenshot of 1.0.0.

## Download and install on macOS

1. Download the [1.0.0 disk image](https://github.com/dayermakova/pump-viewer/releases/download/v1.0.0/PumpViewer-1.0.0-macos-arm64.dmg) from the [published release](https://github.com/dayermakova/pump-viewer/releases/tag/v1.0.0).
2. Verify the DMG in the directory containing the download:

   ```bash
   printf '%s  %s\n' '996d177123aaaa85e0bc62fb2e67355db21dbff2294e1f6fba052588043ef3d0' 'PumpViewer-1.0.0-macos-arm64.dmg' | shasum -a 256 -c -
   ```

3. Open the DMG and copy Pump Viewer to Applications. Launch the application. It is ad-hoc signed, without Developer ID or Apple notarization. Gatekeeper may restrict launch; consult Apple's macOS security guidance and proceed only if you trust the source and verified the download.

The [published checksum file](https://github.com/dayermakova/pump-viewer/releases/download/v1.0.0/SHA256SUMS.txt) also lists a build manifest that is not attached to the release. The command above verifies the DMG alone. No Windows/Linux binary, external solver, FFmpeg or optional GIS packages are included in this macOS distribution. Source users can install GIS extras separately.

The exact application source for the binary is [tag `v1.0.0`](https://github.com/dayermakova/pump-viewer/tree/v1.0.0) (`eaa6e41`).

## Features

| Workflow | Capabilities |
| --- | --- |
| Visualization | 2D maps, interactive PyVista 3D layer views, vertical sections, point probes, saved-time slider and playback |
| Heads and transport | Head, explicit structured-grid drawdown reference selection (first saved, STRT, declared steady-period state, exact saved TOTIM or external heads), supported MF6 GWT concentrations, experimental MT3DMS |
| Model inspection | CBC/listing water budgets, saved-rate Zone Budget, well/drain flux-cell markers, dry/no-flow flags, horizontal gradients and solver diagnostics |
| Calibration and comparison | Calculated observation series, independent measured-head CSV import, residuals, ME/MAE/RMSE/NRMSE, scatter and residual maps, matching-grid scenario differences |
| Mapping and reporting | Labelled contours, native GeoJSON, optional Shapefile/GeoTIFF and reprojection, PDF reports, PNG exports |
| Animation and particles | GIF, PNG sequences, MP4 with external FFmpeg, MODPATH 7 output import and sampled travel-time analysis |
| Large models | Indexed HDS/UCN reads, bounded result caches, on-demand PMWIN CBC indexing, background preparation and display-only 3D LOD |

## Real-model verification

Reported acceptance on mm4 (PMWIN/MODFLOW): 5 × 208 × 209 cells = 217,360 cells; 180 days and 180 saved steps.

| Check | Result |
| --- | ---: |
| Layer 1 head at TOTIM 180 | 149.21–160.60 m |
| DRN OUT | 507.9385 m³/day |
| Budget discrepancy | −0.03% |
| Dry cells | 13 |
| Time to populated map on Mac | ~23 s (previously ~290 s to ready data) |
| Budget file | 1.1 GB, indexed on demand |

Reported source regression results: Linux without optional GIS libraries **735 passed / 27 skipped / 0 failed**; macOS **711 passed / 51 skipped / 0 failed**. These are historical 0.10.x project acceptance observations, not independent validation or performance guarantees. The mm4 input/result dataset is not included in this documentation package.

## Install from source (macOS and Linux)

Use Python 3.12+ (Python 3.13 was used in acceptance), Git, and a working graphical/OpenGL environment. The documented native desktop target is macOS 26+ on Apple Silicon. Linux source workflows have been tested; no packaged Linux or Windows binary is offered.

```bash
git clone https://github.com/dayermakova/pump-viewer.git
cd pump-viewer
git checkout v1.0.0
python3 -m venv .venv
source .venv/bin/activate
python -m pip install .
pump-viewer
```

Optional GIS libraries:

```bash
python -m pip install '.[gis]'
```

For MP4 export, separately install FFmpeg with the H.264 `libx264` encoder; GIF and PNG sequences do not need it. Already calculated models do not require an installed MODFLOW executable.

### Build a local macOS `.app` (Apple Silicon)

From the activated arm64 Python environment:

```bash
python -m pip install -r build/requirements-build.txt
python -m PyInstaller --noconfirm --clean build/pump_viewer.spec
codesign --force --sign - --timestamp=none dist/PumpViewer.app
codesign --verify --deep --strict dist/PumpViewer.app
open dist/PumpViewer.app
```

The local build is ad-hoc signed, not Developer ID signed or notarized. Gatekeeper may restrict launch. This is a local source build, not a redistributable installer. For the published DMG use the [1.0.0 release](https://github.com/dayermakova/pump-viewer/releases/tag/v1.0.0). New redistributable builds require the separate [exact-candidate release procedure](RELEASE_1_0_0.md).

## Quick start

Open a calculated PMWIN folder from **File → Open PMWIN folder…** or drag the folder into the window. It should contain the supported grid, BAS and head result files (for example `discret.dat`, `bas.dat`, `heads.dat`). PMWIN opens at the latest saved step by default. Select a layer and quantity; use the time slider and Play. Under Analysis, open water budget, observations, contours, diagnostics or PDF Report. Use Export for images and video.

```bash
pump-viewer --pmwin /path/to/project
pump-viewer --modflow /path/to/mfsim.nam
pump-viewer disv --modflow /path/to/mfsim.nam --gui
pump-viewer --help
```

For structured models, **Analysis → Drawdown reference…** selects initial STRT heads, a saved frame in a declared steady period (when available), an exact saved TOTIM, the first saved state, or an external reference file. For engineering drawdown from natural or pre-pumping conditions, verify that the chosen reference actually represents those conditions. The default first saved PMWIN state is only a temporal reference; STRT is never substituted implicitly. Measured heads may be imported as CSV with `id,layer,row,column,totim,observed` (one-based grid indices for DIS/PMWIN).

## Known limitations

- The loading-dialog lifecycle was revised for REL-1.0-A; native behaviour is subject to final acceptance.
- MF6 supports documented DIS and convex DISV configurations, with limited coupled GWF/GWT support. DISU, ATS, arbitrary coupled models and MF6 PRT are unsupported. See the format matrix.
- PMWIN binary `.POR` and some observation/deformation variants are unsupported; MT3DMS and deformation are experimental. Calculated series are not measured heads. Zone Budget needs a user-defined zone array.
- Relative drawdown, above-top head flags and diagnostic thresholds require hydrogeological interpretation. Frozen-field particle tracking is not transient tracking; separate MODPATH import provides sampled capture cells and isochrones, not continuous capture boundaries.
- No inferred CRS for ungeoreferenced models. Reprojection, Shapefile and GeoTIFF require optional libraries. Native same-CRS GeoJSON is available without them.
- PySide6 6.12.0 security review SEC-01 was conditionally accepted (`ACCEPT_6_12_0_CONDITIONAL`), not represented as a fix. Review the security record before sensitive deployment.
- No Windows build; Linux GUI requires a working graphics context. Third-party licensing and binary redistribution clearance remain separate from the MIT license.

## Documentation

- [User guide](USER_GUIDE.md) · [CLI reference](CLI_REFERENCE.md) · [Supported formats](SUPPORTED_FORMATS.md)
- [Scientific assumptions](SCIENTIFIC_ASSUMPTIONS.md) · [Known limitations](KNOWN_LIMITATIONS.md)
- [Final desktop workflow](MVP_17_FINAL.md) · [Acceptance and build](MF6_MVP_16.md)
- [Changelog](CHANGELOG.md) · [Release notes](RELEASE_NOTES_v1.0.0.md)

## License and author

Copyright (c) 2026 Daria Ermakova. Pump Viewer application source is licensed under the [MIT License](LICENSE). Third-party libraries retain their own licenses; see [third-party notices](THIRD_PARTY_NOTICES.md) and `THIRD_PARTY_NOTICES`. No external solver or encoder is distributed with this release. See the [third-party source archives](https://github.com/dayermakova/pump-viewer/releases/tag/third-party-sources-v1.0.0) and license/source-access documents supplied with the published binary.

## Contributing

Contributions are welcome: see [CONTRIBUTING.md](CONTRIBUTING.md), the [Code of Conduct](CODE_OF_CONDUCT.md) and the [1.1 roadmap](roadmap-1.1.md). Use [Issues](https://github.com/dayermakova/pump-viewer/issues) for reproducible defects and feature requests, and [Discussions](https://github.com/dayermakova/pump-viewer/discussions) for questions and proposals.
