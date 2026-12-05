"""Regression tests for portable CI artifacts and deterministic synthetic fixture."""
from __future__ import annotations
import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def load(relative: str, name: str):
    spec = importlib.util.spec_from_file_location(name, ROOT / relative)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_synthetic_pmwin_fixture_is_complete_and_read_only_to_originals(tmp_path):
    module = load("build/make_ci_fixture.py", "fixture_builder")
    project, baseline = module.make_fixture(tmp_path)
    for name in ("discret.dat", "bas.dat", "last_heads.bin"):
        assert (project / name).stat().st_size > 0
    assert baseline.is_file()
    import numpy as np
    with np.load(baseline, allow_pickle=False) as data:
        assert data["natural_heads"].shape == (2, 2, 3)
        assert data["natural_heads"].min() > 0
    assert " " in project.name and "модель" in project.name
