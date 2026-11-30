import sys
from pathlib import Path

from pump_viewer.ui import font_resources


def _fake_runtime(monkeypatch, *, module_file, executable, frozen_root=None):
    monkeypatch.setattr(font_resources, "__file__", str(module_file))
    monkeypatch.setattr(sys, "executable", str(executable))
    if frozen_root is None:
        monkeypatch.delattr(sys, "_MEIPASS", raising=False)
    else:
        monkeypatch.setattr(sys, "_MEIPASS", str(frozen_root), raising=False)


def test_resolves_font_from_source_repository_assets(monkeypatch, tmp_path):
    module_file = tmp_path / "src/pump_viewer/ui/font_resources.py"
    module_file.parent.mkdir(parents=True)
    module_file.touch()
    font = tmp_path / "assets/fonts/DejaVuSans.ttf"
    font.parent.mkdir(parents=True)
    font.write_bytes(b"font")
    _fake_runtime(
        monkeypatch,
        module_file=module_file,
        executable=tmp_path / "venv/bin/python",
    )
    assert font_resources.bundled_cyrillic_font() == str(font)


def test_resolves_font_from_pyinstaller_meipass(monkeypatch, tmp_path):
    module_file = tmp_path / "package/ui/font_resources.py"
    module_file.parent.mkdir(parents=True)
    module_file.touch()
    frozen = tmp_path / "bundle"
    font = frozen / "pump_viewer_assets/fonts/DejaVuSans.ttf"
    font.parent.mkdir(parents=True)
    font.write_bytes(b"font")
    _fake_runtime(
        monkeypatch,
        module_file=module_file,
        executable=tmp_path / "bundle/PumpViewer",
        frozen_root=frozen,
    )
    assert font_resources.bundled_cyrillic_font() == str(font)


def test_resolves_font_from_macos_app_resources(monkeypatch, tmp_path):
    module_file = tmp_path / "package/ui/font_resources.py"
    module_file.parent.mkdir(parents=True)
    module_file.touch()
    executable = tmp_path / "PumpViewer.app/Contents/MacOS/PumpViewer"
    executable.parent.mkdir(parents=True)
    font = tmp_path / "PumpViewer.app/Contents/Resources/pump_viewer_assets/fonts/DejaVuSans.ttf"
    font.parent.mkdir(parents=True)
    font.write_bytes(b"font")
    _fake_runtime(
        monkeypatch,
        module_file=module_file,
        executable=executable,
    )
    assert font_resources.bundled_cyrillic_font() == str(font)


def test_returns_none_when_no_bundled_font_exists(monkeypatch, tmp_path):
    module_file = tmp_path / "src/pump_viewer/ui/font_resources.py"
    module_file.parent.mkdir(parents=True)
    module_file.touch()
    _fake_runtime(
        monkeypatch,
        module_file=module_file,
        executable=tmp_path / "venv/bin/python",
    )
    assert font_resources.bundled_cyrillic_font() is None




def test_resolves_font_next_to_windows_executable(monkeypatch, tmp_path):
    module_file = tmp_path / "package/ui/font_resources.py"
    module_file.parent.mkdir(parents=True)
    module_file.touch()
    executable = tmp_path / "PumpViewer/PumpViewer.exe"
    executable.parent.mkdir(parents=True)
    font = executable.parent / "pump_viewer_assets/fonts/DejaVuSans.ttf"
    font.parent.mkdir(parents=True)
    font.write_bytes(b"font")
    _fake_runtime(
        monkeypatch,
        module_file=module_file,
        executable=executable,
    )
    assert font_resources.bundled_cyrillic_font() == str(font)
