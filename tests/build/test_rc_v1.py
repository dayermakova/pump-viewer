"""V1 stage 9.6B: release-candidate naming, manifest helpers, content audit, workflow guard rails."""
import struct
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "build"))
import rc_tools  # noqa: E402


def test_single_version_1_0_0():
    import tomllib
    from pump_viewer import __version__
    assert rc_tools.version() == __version__ == (ROOT / "VERSION").read_text().strip() == "1.0.0"
    assert tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]["version"] == "1.0.0"
    assert '"CFBundleShortVersionString": product_version()' in (ROOT / "build/pump_viewer.spec").read_text()


def test_artifact_names(monkeypatch):
    monkeypatch.delenv("PV_CANDIDATE", raising=False)
    assert rc_tools.artifact_name().startswith("PumpViewer-1.0.0-"+rc_tools.platform_tag())
    monkeypatch.setenv("PV_CANDIDATE", "beta")
    name = rc_tools.artifact_name()
    assert name.startswith("PumpViewer-1.0.0-beta-")
    assert name.endswith((".dmg", ".zip"))
    monkeypatch.setenv("PV_CANDIDATE", "v1.0.0")
    with pytest.raises(SystemExit):
        rc_tools.candidate()


def test_pe_architecture(tmp_path):
    exe = tmp_path / "a.exe"
    data = bytearray(512); data[:2] = b"MZ"; struct.pack_into("<I", data, 0x3C, 0x80)
    data[0x80:0x84] = b"PE\0\0"; struct.pack_into("<H", data, 0x84, 0x8664)
    exe.write_bytes(bytes(data))
    if sys.platform != "darwin":
        assert rc_tools.binary_arch(exe) == "x86_64"


def test_content_audit(tmp_path):
    (tmp_path / "ok" / "lib").mkdir(parents=True); (tmp_path / "ok" / "lib" / "a.dll").write_bytes(b"x")
    (tmp_path / "ok" / "certifi").mkdir(); (tmp_path / "ok" / "certifi" / "cacert.pem").write_bytes(b"x")
    assert rc_tools.audit_tree(tmp_path / "ok") == []                  # public CA bundle allowed
    for bad in ("synthetic/heads.dat", "x/private-model.blend", "m.rar", "v/clip.mp4", ".venv/x", "k/id_rsa", "c.pem"):
        p = tmp_path / "bad" / bad; p.parent.mkdir(parents=True, exist_ok=True); p.write_bytes(b"x")
    reasons = {b["path"]: b["reason"] for b in rc_tools.audit_tree(tmp_path / "bad")}
    assert "m.rar" in reasons and "v/clip.mp4" in reasons and "c.pem" in reasons and "k/id_rsa" in reasons


def test_ffmpeg_never_bundled_and_logged_in_ci(tmp_path):
    """RC1 FFmpeg decision: CI-only install, version + libx264 in the log, manifest says not bundled."""
    import json
    from pathlib import Path
    root = Path(__file__).resolve().parents[2]
    for rel in ("ffmpeg.exe", "bin/ffmpeg", "_internal/PySide6/Qt/lib/libavcodec.so.63", "Frameworks/libswscale.8.dylib",
                "avformat-61.dll"):
        p = tmp_path / "dist" / rel
        p.parent.mkdir(parents=True, exist_ok=True); p.write_bytes(b"x")
    found = {b["path"] for b in rc_tools.audit_tree(tmp_path / "dist") if b["reason"].startswith("FFmpeg")}
    assert len(found) == 5, found
    ok = tmp_path / "ok" / "PySide6"; ok.mkdir(parents=True); (ok / "QtCore.abi3.so").write_bytes(b"x")
    assert rc_tools.audit_tree(tmp_path / "ok") == []
    assert json.loads((root / "build/manifest.template.json").read_text())["FFmpeg bundled"] is False
    assert '"FFmpeg bundled": False' in (root / "build/build.py").read_text()
