import numpy as np
import pytest
from pump_viewer.core import StructuredGrid, GeometryError, DimensionMismatchError


def grid():
    return StructuredGrid(2, 3, 4, [2, 4, 6, 8], [3, 5, 7],
                          np.arange(12).reshape(3, 4) + 100,
                          np.stack((np.full((3, 4), 90), np.full((3, 4), 80))))


def test_grid_geometry_and_thickness():
    g = grid()
    g.validate()
    assert g.shape == (2, 3, 4) and g.cell_count == 24
    np.testing.assert_array_equal(g.layer_top(0), g.top)
    np.testing.assert_array_equal(g.layer_top(1), g.botm[0])
    np.testing.assert_array_equal(g.layer_bottom(1), g.botm[1])
    assert g.cell_thickness(0, 2, 3) == 21
    assert g.cell_thickness(1, 2, 3) == 10
    with pytest.raises(IndexError):
        g.layer_top(2)


@pytest.mark.parametrize("change", [
    lambda g: g.delr.__setitem__(0, 0),
    lambda g: g.delc.__setitem__(1, -1),
    lambda g: g.top.__setitem__((1, 2), np.nan),
    lambda g: g.botm.__setitem__((0, 0, 0), 101),
    lambda g: g.botm.__setitem__((1, 1, 2), 91),
])
def test_invalid_geometry(change):
    g = grid()
    change(g)
    with pytest.raises(GeometryError):
        g.validate()


def test_invalid_shape_and_laycbd():
    g = grid()
    g.delr = np.ones(3)
    with pytest.raises(DimensionMismatchError, match="delr"):
        g.validate()
    g = grid()
    g.laycbd = np.array([1, 0])
    with pytest.raises(GeometryError, match="LAYCBD"):
        g.validate()


def test_zero_thickness_deeper_layer_allowed():
    g = grid()
    g.botm[1, 0, 0] = 90
    g.validate()
