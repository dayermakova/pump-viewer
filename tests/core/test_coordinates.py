import numpy as np
import pytest
from pump_viewer.core import GridTransform, StructuredGrid


def fixture_grid():
    return StructuredGrid(2, 3, 4, [2, 4, 6, 8], [3, 5, 7],
                          np.arange(12).reshape(3, 4) + 100,
                          np.stack((np.full((3, 4), 90), np.full((3, 4), 80))))


def test_north_first_southwest_origin_non_square():
    t = GridTransform(fixture_grid())
    assert t.cell_center(0, 0) == (1, 13.5)
    assert t.cell_center(2, 3) == (16, 3.5)
    assert t.cell_corners(0, 1) == ((2, 12), (6, 12), (6, 15), (2, 15))
    assert t.cell_center(0, 1) != t.cell_center(1, 0)  # row/col transposition
    assert t.cell_center(0, 0) != (1, 1.5)  # vertical mirror


def test_rotation_roundtrip():
    t = GridTransform(fixture_grid(), 1000, -500, 37, "EPSG:XXXX")
    for x, y in [(0, 0), (1, 13.5), (16, 3.5), (20, 15)]:
        world = t.model_to_world(x, y)
        np.testing.assert_allclose(t.world_to_model(*world), (x, y), atol=1e-10, rtol=0)
    t90 = GridTransform(fixture_grid(), 10, 20, 90)
    np.testing.assert_allclose(t90.model_to_world(2, 3), (7, 22), atol=1e-12)


def test_orientation_flags_explicit():
    t = GridTransform(fixture_grid(), row_zero_north=False, col_zero_west=False)
    assert t.cell_center(0, 0) == (19, 1.5)
    with pytest.raises(IndexError):
        t.cell_center(3, 0)
