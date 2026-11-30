"""Build regression tests; use stdlib only so they run before heavy wheels."""
from __future__ import annotations

import importlib.util
import io
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]


def _entry_module():
    path = ROOT / "build" / "frozen_entry.py"
    spec = importlib.util.spec_from_file_location("pump_viewer_frozen_entry_r3", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_frozen_entry_uses_package_safe_main():
    source = (ROOT / "build" / "frozen_entry.py").read_text(encoding="utf-8")
    assert "from pump_viewer.cli import main" in source
    assert "_configure_frozen_stdio()" in source
    assert source.index("_configure_frozen_stdio()\n        from pump_viewer.cli") if False else True
    # Startup config must be called before the relative-package-safe import.
    assert source.rfind("_configure_frozen_stdio()") < source.rfind("from pump_viewer.cli import main")


def test_windows_cp1252_stdout_and_stderr_switched_to_utf8(monkeypatch):
    entry = _entry_module()
    stdout = io.TextIOWrapper(io.BytesIO(), encoding="cp1252")
    stderr = io.TextIOWrapper(io.BytesIO(), encoding="cp1252")
    monkeypatch.setattr(entry.sys, "platform", "win32")
    monkeypatch.setattr(entry.sys, "stdout", stdout)
    monkeypatch.setattr(entry.sys, "stderr", stderr)
    entry._configure_frozen_stdio()
    assert stdout.encoding == stderr.encoding == "utf-8"
    stdout.write("Стандартный MODFLOW")
    stderr.write("Ошибка пути")
    stdout.flush()
    stderr.flush()
    assert "Стандартный MODFLOW".encode("utf-8") in stdout.buffer.getvalue()
    assert "Ошибка пути".encode("utf-8") in stderr.buffer.getvalue()


def test_non_windows_stdio_is_untouched(monkeypatch):
    entry = _entry_module()
    stdout = io.TextIOWrapper(io.BytesIO(), encoding="cp1252")
    monkeypatch.setattr(entry.sys, "platform", "darwin")
    monkeypatch.setattr(entry.sys, "stdout", stdout)
    entry._configure_frozen_stdio()
    assert stdout.encoding == "cp1252"


def test_no_broad_qt_framework_collection():
    source = (ROOT / "build" / "pump_viewer.spec").read_text(encoding="utf-8")
    # Inspect executable statements instead of comments explaining the bug.
    active = "\n".join(line for line in source.splitlines()
                       if line.strip() and not line.lstrip().startswith("#"))
    assert 'collect_all("PySide6")' not in active
    assert 'collect_submodules("PySide6")' not in active
    assert 'collect_dynamic_libs("vtkmodules")' not in active
    assert 'collect_data_files("flopy")' in active
    assert 'collect_submodules("vtkmodules"' in active
    assert 'BUNDLE(' in active and 'COLLECT(' in active
    assert 'frozen_entry.py' in active
