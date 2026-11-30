import numpy as np
import pytest
from pump_viewer.core import BoundaryConditions, DimensionMismatchError


def test_ibound_sign_and_masks():
    values = np.array([[[-2, 0], [3, -1]]], dtype=np.int32)
    bc = BoundaryConditions(values)
    values[0, 0, 0] = 0
    assert bc.ibound[0, 0, 0] == -2
    np.testing.assert_array_equal(bc.is_active, [[[False, False], [True, False]]])
    np.testing.assert_array_equal(bc.is_inactive, [[[False, True], [False, False]]])
    np.testing.assert_array_equal(bc.is_constant_head, [[[True, False], [False, True]]])


@pytest.mark.parametrize("array", [np.ones((2, 3)), np.ones((1, 2, 2), dtype=bool)])
def test_reject_bad_ibound(array):
    with pytest.raises(DimensionMismatchError):
        BoundaryConditions(array)
