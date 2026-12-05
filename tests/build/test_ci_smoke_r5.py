"""Build G round 5: fixture/time selection and portable CLI checks."""
from __future__ import annotations

import importlib.util
from pathlib import Path
import json
import pytest

ROOT = Path(__file__).resolve().parents[2]


def load(path, name):
    spec = importlib.util.spec_from_file_location(name, ROOT / path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_fixture_layer_time_match(tmp_path):
    fixture = load("build/make_ci_fixture.py", "g5_fixture")
    smoke = load("build/smoke_test.py", "g5_smoke")
    project, baseline = fixture.make_fixture(tmp_path)
    assert (project / "last_heads.bin").is_file()
    assert baseline.is_file()
    info = {"kind": "pump-viewer-ci-pmwin", "nlay": fixture.FIXTURE_NLAY,
            "totim": fixture.FIXTURE_TOTIM}
    smoke.validate_fixture_selection(info, layer=2, totim=12)
    with pytest.raises(ValueError, match=r"Layer 3 outside 1\.\.2"):
        smoke.validate_fixture_selection(info, layer=3, totim=12)
    with pytest.raises(ValueError, match="TOTIM"):
        smoke.validate_fixture_selection(info, layer=2, totim=180)


def test_ci_fixture_metadata_and_unicode_output(tmp_path, monkeypatch):
    fixture = load("build/make_ci_fixture.py", "g5_fixture_stdout")
    class LegacyStream:
        encoding = "cp1252"
        def __init__(self): self.parts = []
        def write(self, s):
            s.encode(self.encoding)
            self.parts.append(s)
        def flush(self): pass
    stream = LegacyStream()
    monkeypatch.setattr(fixture.sys, "stdout", stream)
    fixture._safe_print("модель с пробелами")
    assert stream.parts
    # Invocation via main creates metadata without depending on console encoding.
    monkeypatch.setattr(fixture.sys, "argv", ["fixture", "--directory", str(tmp_path)])
    fixture.main()
    info = json.loads((tmp_path / "fixture-info.json").read_text(encoding="utf-8"))
    assert info["nlay"] == 2 and info["totim"] == 12
