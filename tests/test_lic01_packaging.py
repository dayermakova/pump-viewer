"""LIC-01 tests; no Qt or PyInstaller runtime needed."""
from pathlib import Path
import importlib.util
import subprocess
import sys

import pytest

TOOLS = Path(__file__).resolve().parents[1] / "build" / "rc_tools.py"
spec = importlib.util.spec_from_file_location("lic01_rc_tools", TOOLS)
rc = importlib.util.module_from_spec(spec)
spec.loader.exec_module(rc)

FORBIDDEN = [
    "Contents/Frameworks/PySide6/Qt/lib/QtDataVisualization.framework/Versions/A/QtDataVisualization",
    "Contents/Resources/PySide6/QtDataVisualization.abi3.so",
    "Contents/Frameworks/QtVirtualKeyboardQml",
    "Contents/Frameworks/PySide6/Qt/lib/QtVirtualKeyboard.framework/Versions/Current",
    "Contents/Frameworks/PySide6/Qt/plugins/platforminputcontexts/libqtvirtualkeyboardplugin.dylib",
    "PySide6/Qt/qml/QtQuick/VirtualKeyboard/Styles/qmldir",
    "PySide6/Qt/qml/QtQuick/VirtualKeyboard/Plugins/libqtquickvirtualkeyboardplugin.dylib",
    "PySide6/Qt/qml/QtCharts/qmldir",
    "PySide6/QtCharts.abi3.so",
    "QtCharts.framework/Versions/A/QtCharts",
    "Charts.framework/Resources/Info.plist",
    "PySide6/Qt6Charts.dll",
    "PySide6/Qt6DataVisualization.dll",
    "PySide6/Qt6VirtualKeyboard.dll",
    "PySide6/plugins/platforminputcontexts/qtvirtualkeyboardplugin.dll",
    "PySide6/Qt/lib/libQt6Charts.so.6",
    "PySide6.QtCharts",
]
ALLOWED = [
    "Contents/Frameworks/libvtkChartsCore.dylib",
    "Contents/Frameworks/vtkmodules/__dot__dylibs/libvtkChartsCore.dylib",
    "Contents/Frameworks/vtkmodules/vtkChartsCore.cpython-313-darwin.so",
    "Contents/Resources/libvtkChartsCore.dylib",
    "PySide6/QtCore.abi3.so",
    "PySide6/Qt/plugins/platforms/libqcocoa.dylib",
    "PySide6/Qt/lib/QtQuick.framework/Versions/A/QtQuick",
    "PySide6/QtWidgets.pyd",
    "certifi/cacert.pem",
]

@pytest.mark.parametrize("name", FORBIDDEN)
def test_forbidden(name, tmp_path):
    path = tmp_path / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.touch()
    assert rc.is_forbidden_qt_path(name)
    assert rc.is_forbidden_qt_path(name.replace("/", "\\"))
    assert any(x["reason"].startswith("LIC-01") for x in rc.audit_tree(tmp_path))

@pytest.mark.parametrize("name", ALLOWED)
def test_allowed(name, tmp_path):
    path = tmp_path / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.touch()
    assert not rc.is_forbidden_qt_path(name)
    assert rc.audit_tree(tmp_path) == []


def test_toc_destination_source_and_symlink():
    good = ("libvtkChartsCore.dylib", "/wheel/vtk/libvtkChartsCore.dylib", "BINARY")
    bad = [("PySide6.QtCharts", "/wheel/QtCharts.py", "PYMODULE"),
           ("alias", "/wheel/Qt6VirtualKeyboard.dll", "BINARY"),
           ("alias2", "../QtDataVisualization.framework/QtDataVisualization", "SYMLINK"),
           ("PySide6/Qt/qml/QtQuick/VirtualKeyboard/qmldir", "/wheel/qmldir", "DATA")]
    assert rc.filter_qt_gpl_toc([good, *bad]) == [good]


def test_audit_symlink_and_empty_framework(tmp_path):
    (tmp_path / "QtCharts.framework").mkdir()
    try:
        (tmp_path / "alias").symlink_to("QtCharts.framework/missing")
    except OSError:
        pytest.skip("symlinks unavailable")
    paths = {x["path"] for x in rc.audit_tree(tmp_path)}
    assert {"QtCharts.framework", "alias"} <= paths


def test_cli_fails_closed(tmp_path):
    cmd = [sys.executable, str(TOOLS)]
    assert subprocess.run([*cmd, str(tmp_path)], capture_output=True).returncode == 0
    (tmp_path / "Qt6Charts.dll").touch()
    assert subprocess.run([*cmd, str(tmp_path)], capture_output=True).returncode == 1
    assert subprocess.run([*cmd, str(tmp_path / "absent")], capture_output=True).returncode == 2
