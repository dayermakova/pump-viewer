"""Validate macOS bundle metadata without requiring macOS or PyInstaller."""
import importlib.util
import plistlib
from pathlib import Path

import pytest

TOOLS = Path(__file__).resolve().parents[1] / "build" / "rc_tools.py"
spec = importlib.util.spec_from_file_location("macos_minimum_rc_tools", TOOLS)
rc = importlib.util.module_from_spec(spec)
spec.loader.exec_module(rc)


@pytest.mark.parametrize("value", ["13.0", "14.4", "26.0", None])
def test_bundle_minimum(value, tmp_path):
    plist = tmp_path / "Contents" / "Info.plist"
    plist.parent.mkdir()
    with plist.open("wb") as stream:
        plistlib.dump({} if value is None else {"LSMinimumSystemVersion": value}, stream)
    if value == "26.0":
        assert rc.macos_bundle_minimum(tmp_path) == "26.0"
    else:
        with pytest.raises(ValueError, match="LSMinimumSystemVersion"):
            rc.macos_bundle_minimum(tmp_path)


@pytest.mark.parametrize("overrides,error", [
    ({}, None),
    ({"LSBackgroundOnly": False, "LSUIElement": False}, None),
    ({"LSBackgroundOnly": True}, "LSBackgroundOnly"),
    ({"LSUIElement": True}, "LSUIElement"),
    ({"LSBackgroundOnly": "false"}, "LSBackgroundOnly"),
    ({"LSUIElement": 1}, "LSUIElement"),
    ({"CFBundleIdentifier": "com.example.PumpViewer"}, "CFBundleIdentifier"),
    ({"CFBundleIdentifier": ""}, "CFBundleIdentifier"),
])
def test_foreground_bundle(overrides, error, tmp_path):
    plist = tmp_path / "Contents" / "Info.plist"
    plist.parent.mkdir()
    info = {"CFBundleIdentifier": rc.MACOS_BUNDLE_IDENTIFIER, **overrides}
    with plist.open("wb") as stream:
        plistlib.dump(info, stream)
    if error is None:
        assert rc.macos_bundle_identifier(tmp_path) == "me.dayermakova.pumpviewer"
    else:
        with pytest.raises(ValueError, match=error):
            rc.macos_bundle_identifier(tmp_path)
