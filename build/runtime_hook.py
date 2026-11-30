"""Runtime hook intentionally leaves Qt plugin paths to PyInstaller's Qt hooks.

The bundled platform/image/style plugins are collected by pump_viewer.spec.
Never force QT_QPA_PLATFORM or clear PyInstaller's QT_PLUGIN_PATH variables.
The application itself enables offscreen mode only when the caller explicitly
sets QT_QPA_PLATFORM=offscreen, as implemented in pump_viewer.cli.
"""
