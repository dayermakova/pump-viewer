# PyInstaller spec for Pump Viewer.
# Run from repository root: python -m PyInstaller --noconfirm build/pump_viewer.spec
from pathlib import Path
import sys
import os
import importlib.util

from PyInstaller.utils.hooks import collect_data_files, collect_submodules

ROOT = Path.cwd().resolve()
if not (ROOT / "pyproject.toml").is_file():
    spec_location = Path(SPECPATH).resolve()
    for candidate in (spec_location, spec_location.parent, spec_location.parent.parent):
        if (candidate / "pyproject.toml").is_file():
            ROOT = candidate
            break
# Import the same policy used by the final distribution audit.
sys.path.insert(0, str(ROOT / "build"))
from rc_tools import (MACOS_BUNDLE_IDENTIFIER, MACOS_MINIMUM, macos_bundle_identifier,
                      filter_qt_gpl_toc, filter_readline_toc, filter_qt_pdf_toc, version as product_version, release_channel as product_channel)

FONT = ROOT / "assets" / "fonts" / "DejaVuSans.ttf"
ENTRY = ROOT / "build" / "frozen_entry.py"
if not FONT.is_file():
    raise SystemExit(f"Required Cyrillic font is missing: {FONT}")
if not ENTRY.is_file():
    raise SystemExit(f"Frozen entry point is missing: {ENTRY}")

datas = [(str(FONT), "pump_viewer_assets/fonts")]
binaries = []
hiddenimports = [
    "pump_viewer",
    "pump_viewer.cli",
    "pump_viewer.ui.main_window",
    "pump_viewer.ui.budget_panel",
    "pump_viewer.ui.particle_view",
    "pump_viewer.ui.particle_batch",
    "pump_viewer.analysis.particles",
    "pump_viewer.io.budget.batch",
    "PySide6.QtCore",
    "PySide6.QtGui",
    "PySide6.QtWidgets",
    "pyvista",
    "pyvistaqt",
    "vtk",
    "flopy",
]

# Explicit candidate modules, including dynamic CLI imports and Qt dialogs.
hiddenimports += ["pump_viewer.release_smoke", "matplotlib.backends.backend_pdf",
                  "matplotlib.backends.backend_qtagg"]
# Pure application modules only; do not broaden the Qt collection policy.
hiddenimports += ["pump_viewer." + ".".join(p.relative_to(ROOT / "src" / "pump_viewer").with_suffix("").parts)
                  for p in (ROOT / "src" / "pump_viewer").rglob("*.py")
                  if p.name not in ("__init__.py", "__main__.py")]
if os.environ.get("PV_BUILD_GIS") == "1":
    for package in ("shapefile", "pyproj", "rasterio"):
        if importlib.util.find_spec(package) is None:
            raise SystemExit(f"PV_BUILD_GIS=1 requires {package}")
        hiddenimports.append(package)
    hiddenimports += collect_submodules("rasterio", on_error="warn once")

# Avoid collect_all("PySide6") and collecting the entire Qt wheel as data/binaries.
# On macOS that packages framework symlinks as both DATA and BINARY, leading
# to FileExistsError on Qt3DAnimation.framework/Resources during COLLECT.
# PyInstaller's official PySide6 hooks collect the Qt native dependencies,
# required platform plugins, image formats and styles for imported Qt modules.
# Importing QtCore, QtGui and QtWidgets via the actual UI triggers those hooks.
# Explicitly import QtPrintSupport only if the application later uses it.
# Do not walk all Qt frameworks or QML modules: they are not used by this UI.

# Dynamically imported VTK modules must be visible to analysis; PyInstaller's
# vtkmodules hooks resolve their platform-specific shared-library dependencies.
# Avoid collect_all("vtkmodules")/collect_dynamic_libs("vtkmodules") here to
# prevent duplicate physical library/framework entries in the TOC.
hiddenimports += collect_submodules("vtkmodules", on_error="warn once")

# The supported MODFLOW readers use flopy package data, and PyVista has
# packaged non-code resources. Add DATA only; native modules are handled by
# automatic dependency scanning and package hooks.
datas += collect_data_files("flopy")
datas += collect_data_files("pyvista")
hiddenimports += collect_submodules("flopy", on_error="warn once")

# pyvistaqt uses dynamic import paths but does not require a second Qt tree.
hiddenimports += collect_submodules("pyvistaqt", on_error="warn once")

a = Analysis(
    [str(ENTRY)],
    pathex=[str(ROOT / "src")],
    binaries=binaries,
    datas=datas,
    hiddenimports=sorted(set(hiddenimports)),
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[str(ROOT / "build" / "runtime_hook.py")],
    excludes=([] if os.environ.get("PV_BUILD_GIS") == "1" else ["shapefile", "pyproj", "rasterio"]) + ["tkinter", "test", "tests",
              "PySide6.QtDataVisualization", "PySide6.QtVirtualKeyboard",
              "PySide6.QtVirtualKeyboardQml", "PySide6.QtCharts", "readline",
              "PySide6.QtPdf", "PySide6.QtPdfWidgets", "PySide6.QtWebEngineCore",
              "PySide6.QtWebEngineWidgets", "PySide6.QtWebEngineQuick"],
    noarchive=False,
)

# Qt GUI hooks can collect unused platform input plugins and their native
# dependency trees even when the corresponding Python modules are excluded.
# Filter all Analysis TOCs before PyInstaller constructs framework aliases.
a.binaries = filter_qt_gpl_toc(a.binaries)
a.datas = filter_qt_gpl_toc(a.datas)
a.pure = filter_qt_gpl_toc(a.pure)
a.binaries = filter_readline_toc(a.binaries)
a.datas = filter_readline_toc(a.datas)
a.pure = filter_readline_toc(a.pure)

a.binaries = filter_qt_pdf_toc(a.binaries)
a.datas = filter_qt_pdf_toc(a.datas)
a.pure = filter_qt_pdf_toc(a.pure)

pyz = PYZ(a.pure)
exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="PumpViewer",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=True,
    disable_windowed_traceback=False,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    name="PumpViewer",
)

if sys.platform == "darwin":
    app = BUNDLE(
        coll,
        name="PumpViewer.app",
        icon=None,
        bundle_identifier=MACOS_BUNDLE_IDENTIFIER,
        info_plist={
            "CFBundleName": "Pump Viewer",
            "CFBundleDisplayName": "Pump Viewer",
            "CFBundleShortVersionString": product_version(),
            "CFBundleVersion": product_version(),
            "PumpViewerReleaseChannel": product_channel(),
            "LSMinimumSystemVersion": MACOS_MINIMUM,
            # PyInstaller defaults to background-only for console=True.
            # Keep console CLI support, but make this a regular foreground app.
            "LSBackgroundOnly": False,
            "NSHighResolutionCapable": True,
        },
    )
    macos_bundle_identifier(Path(app.name))
