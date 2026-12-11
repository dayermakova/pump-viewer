# Pump Viewer 0.10.0 beta

**Source-only prerelease** · MIT · Daria Ermakova

Pump Viewer 0.10.0 beta expands the original PMWIN/MODFLOW post-processor into a desktop workflow for groundwater model inspection, comparison, diagnostics and reporting. This prerelease distributes source code only. A prebuilt macOS binary is deferred until LIC-02 licensing clearance.

## Highlights since 0.9.0 beta

- MODFLOW 6 GWF/DIS and convex DISV support, with supported coupled GWF/GWT concentrations.
- Head and drawdown maps, interactive 3D layers, vertical sections, time slider and animation. PMWIN opens at the latest saved state by default.
- Scenario comparison, independent observed-versus-calculated head calibration, saved-rate Zone Budget and MODPATH 7 result import.
- Contours, GIS overlays, GeoJSON export and optional Shapefile/GeoTIFF; model diagnostics and engineering PDF reports.
- External MODFLOW runner in an independent working copy, with solver log, convergence diagnostics and cancellation.
- Indexed binary reads, bounded caches, background preparation, lazy PMWIN budget indexing and improved desktop startup.
- Native macOS arm64 source build; Linux source workflow. GIF, PNG sequences and optional external FFmpeg MP4 export.

## Reported acceptance

| Platform | Passed | Skipped | Failed |
| --- | ---: | ---: | ---: |
| Linux, without GIS extras | 735 | 27 | 0 |
| macOS | 711 | 51 | 0 |

## Getting started

Use the source archive attached automatically by GitHub, or clone the tagged repository. Python 3.12+ and a working graphical/OpenGL environment are required.

```bash
git clone https://github.com/dayermakova/pump-viewer.git
cd pump-viewer
git checkout v0.10.0-beta
python3 -m venv .venv
source .venv/bin/activate
python -m pip install .
pump-viewer
```

Open calculated PMWIN folders from File or drag-and-drop, or use `pump-viewer --modflow /path/to/mfsim.nam` for supported MF6 structured models. See the [README](https://github.com/dayermakova/pump-viewer/blob/v0.10.0-beta/README.md) for a local macOS application build and optional dependencies.

## Known issues and scientific scope

An empty “Opening model” dialog may remain after loading; this is a known cosmetic issue. Drawdown relative to the first saved head is not necessarily drawdown from natural conditions. Calibration requires independent measurements; Zone Budget requires defined zones. Supported formats are limited; DISU, ATS, arbitrary coupled MF6 models and MF6 PRT are not supported. Some MT3DMS and deformation workflows remain experimental. Review the scientific assumptions and known limitations before engineering use.

No prebuilt binary, solver or FFmpeg is shipped. Local macOS builds are ad-hoc signed and not notarized. Third-party license obligations and the conditionally accepted PySide6 SEC-01 review remain applicable.

## Links

[Project website](https://dayermakova.github.io/pump-viewer/) · [Source repository](https://github.com/dayermakova/pump-viewer) · [Issues](https://github.com/dayermakova/pump-viewer/issues)

Copyright (c) 2026 Daria Ermakova. Application source under MIT; third-party components under their respective licenses.

