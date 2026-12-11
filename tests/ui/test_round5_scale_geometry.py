"""Checks physical scale geometry and readable legend decisions (no synthetic needed)."""
from types import SimpleNamespace
import numpy as np
from pump_viewer.ui.scale_geometry import reference_geometry


class IdentityTransform:
    def model_to_world(self, x, y):
        return float(x), float(y)


def _fake_synthetic():
    grid = SimpleNamespace(delr=np.full(80, 10.), delc=np.full(60, 10.))
    return SimpleNamespace(grid=grid, transform=IdentityTransform())


def test_synthetic_reference_bar_exactly_200_world_metres():
    start, end, north, length = reference_geometry(_fake_synthetic())
    assert length == 200.0
    assert np.isclose(np.linalg.norm(end - start), 200.0, rtol=0, atol=1e-10)
    assert start[0] < end[0] < 0  # whole bar lies to west of model
    assert north[1] > start[1]


def test_reference_bar_length_survives_grid_rotation():
    class Rotation:
        def model_to_world(self, x, y):
            angle = np.deg2rad(32.)
            return (float(100 + x*np.cos(angle) - y*np.sin(angle)),
                    float(200 + x*np.sin(angle) + y*np.cos(angle)))
    model = _fake_synthetic()
    model.transform = Rotation()
    p0, p1, pn, length = reference_geometry(model)
    assert abs(np.linalg.norm(p1-p0) - length) < 1e-10
    assert np.isclose(np.dot(p1-p0, pn-p0), 0, atol=1e-8)


def test_small_synthetic_reference_bar_is_bounded():
    model = SimpleNamespace(grid=SimpleNamespace(delr=np.full(4,10.), delc=np.full(3,10.)),
                            transform=IdentityTransform())
    p0, p1, _, length = reference_geometry(model)
    assert length == 10.0
    assert np.linalg.norm(p1-p0) == 10.0
