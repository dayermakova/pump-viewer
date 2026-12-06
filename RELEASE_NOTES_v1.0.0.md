# Pump Viewer 1.0.0

**MIT** · Daria Ermakova

Pump Viewer 1.0.0 consolidates the 0.10.x visualization and engineering workflows for calculated PMWIN/MODFLOW and supported MODFLOW 6 DIS/DISV results. It provides visual inspection, engineering analysis and reporting without requiring a new simulation. No new numerical algorithms or dependency upgrades are included in this version transition.

Application source is tagged at `eaa6e416516d56103b52d5a481900854c26a27ff`. The original review-tool commit is `5a1fecd7e906d4be6f6c5518278fc70fe705e8bb` on branch `release/1.0.0`.

## Highlights since 0.10.0 beta

- Structured-grid drawdown reference selector: initial STRT heads, a saved frame in a declared steady period when supported, an exact saved TOTIM, the first saved state, or an external reference file. These are distinct choices; none is silently described as natural background. The default first saved PMWIN state is only a temporal reference; STRT is never substituted implicitly.
- Revised loading-dialog lifecycle and public-source verifier.
- macOS arm64 ad-hoc disk image for Apple Silicon (macOS 26+).

The 0.10.x feature set remains: head and drawdown maps, interactive 3D layers, vertical sections, time slider and animation; supported MF6 GWT concentrations; water budgets, saved-rate Zone Budget, observations and calibration, scenario comparison, MODPATH 7 import; contours and GIS exports; diagnostics and PDF reports; GIF, PNG sequences and optional external FFmpeg MP4 export.

## macOS arm64 disk image

| File | SHA-256 |
| --- | --- |
| PumpViewer-1.0.0-macos-arm64.dmg | 996d177123aaaa85e0bc62fb2e67355db21dbff2294e1f6fba052588043ef3d0 |

The image is ad-hoc signed and not notarized (not Developer ID signed). Gatekeeper may restrict the first launch. Follow Apple’s macOS security guidance for trusted non-notarized applications; proceed only after verifying the download. It requires macOS 26+ on Apple Silicon. No Windows or Linux binary is provided. No external solver or FFmpeg is bundled. Optional GIS packages are not included in this reviewed binary configuration.

Verify the download:

```bash
printf '%s  %s\n' '996d177123aaaa85e0bc62fb2e67355db21dbff2294e1f6fba052588043ef3d0' 'PumpViewer-1.0.0-macos-arm64.dmg' | shasum -a 256 -c -
```

The published `SHA256SUMS.txt` also lists `build-manifest.json`, which is not attached to this release. The command above verifies the DMG alone.

## Reported acceptance

Historical acceptance on the real mm4 PMWIN/MODFLOW project: 5 × 208 × 209 cells (217,360 cells), 180-day simulation, 180 saved states. At TOTIM 180, layer 1 head range 149.21–160.60 m; DRN OUT 507.9385 m³/day; budget discrepancy −0.03%; 13 dry cells. The populated map was observed after approximately 23 seconds on Mac (previously approximately 290 seconds to ready data). The 1.1 GB budget.dat is indexed on demand. These observations are case-specific, not performance guarantees or independent model validation, and are not new 1.0.0 test results.

| Platform | Passed | Skipped | Failed |
| --- | ---: | ---: | ---: |
| Linux, without GIS extras | 735 | 27 | 0 |
| macOS | 711 | 51 | 0 |

These are historical 0.10.x source regression results.

## Getting started

Download the macOS arm64 disk image above, or install from source (Python 3.12+; Python 3.13 was used in acceptance):

```bash
git clone https://github.com/dayermakova/pump-viewer.git
cd pump-viewer
git checkout v1.0.0
python3 -m venv .venv
source .venv/bin/activate
python -m pip install .
pump-viewer
```

Open calculated PMWIN folders from File or drag-and-drop, or use `pump-viewer --modflow /path/to/mfsim.nam` for supported MF6 structured models. See the [README](https://github.com/dayermakova/pump-viewer/blob/v1.0.0/README.md).

## Known issues and scientific scope

The loading-dialog lifecycle was revised for this release; native behaviour is subject to final acceptance. Drawdown relative to the first saved head is not necessarily drawdown from natural conditions. Calibration requires independent measurements; Zone Budget requires defined zones. Supported formats are limited; DISU, ATS, arbitrary coupled MF6 models and MF6 PRT are not supported. Some MT3DMS and deformation workflows remain experimental. Review the [scientific assumptions](https://github.com/dayermakova/pump-viewer/blob/v1.0.0/SCIENTIFIC_ASSUMPTIONS.md) and [known limitations](https://github.com/dayermakova/pump-viewer/blob/v1.0.0/KNOWN_LIMITATIONS.md) before engineering use.

## License and third-party sources

Copyright (c) 2026 Daria Ermakova. Application source under the [MIT License](https://github.com/dayermakova/pump-viewer/blob/v1.0.0/LICENSE); third-party components under their respective licenses.

Third-party source archives: https://github.com/dayermakova/pump-viewer/releases/tag/third-party-sources-v1.0.0

## Links

[Project website](https://dayermakova.github.io/pump-viewer/) · [Source repository](https://github.com/dayermakova/pump-viewer) · [Issues](https://github.com/dayermakova/pump-viewer/issues)
