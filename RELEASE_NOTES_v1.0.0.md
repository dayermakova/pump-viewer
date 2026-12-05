# Pump Viewer 1.0.0

Open-source groundwater model visualization and post-processing by Daria Ermakova (MIT). This release consolidates the 0.10.x workflows for PMWIN/MODFLOW and supported MODFLOW 6 DIS/DISV results: head and drawdown maps, 3D views, transient playback, GWT concentration, water/zone budgets, observations and calibration, scenario comparison, MODPATH, GIS contours, diagnostics, PDF reports and image/video export.

Structured-grid drawdown now has an explicit reference selector. Starting heads, saved steady-period heads (when supported), an exact saved time, first saved heads and independent reference files are distinct choices; none is silently described as natural background. The loading-dialog lifecycle was revised. The version transition does not change the dependency stack or numerical kernels.

Historical acceptance on the real mm4 PMWIN project (217,360 cells, 180 days): layer 1 head at day 180 149.21–160.60 m; DRN outflow 507.9385 m³/day; budget discrepancy −0.03%; 13 dry cells. The populated map was observed after about 23 seconds on the acceptance Mac. Historical 0.10.x regression: Linux 735 passed/27 skipped and macOS 711 passed/51 skipped, zero failures. These are not new 1.0.0 test results or independent model validation.

Source installation: see README. A macOS arm64 DMG may be attached only after exact-candidate LIC-02 and owner approval; it is ad-hoc signed, not notarized, requires macOS 26+, and includes third-party notices, source access and LGPL replacement instructions. No external solver or FFmpeg is bundled. Optional GIS packages are not included in this reviewed binary configuration. See KNOWN_LIMITATIONS and SCIENTIFIC_ASSUMPTIONS. No Windows installer is promised.
