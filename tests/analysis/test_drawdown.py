import numpy as np
import pytest
from pump_viewer.analysis import BaselineMapping, DrawdownService


def test_signed_drawdown_intersection_and_constant_head(make_dataset):
    bounds = np.array([[[-1, 1, 0, 1, 1]]])
    base = make_dataset(np.array([[[[10, 10, 10, -1e30, 7]]]], float), ibound=bounds)
    pump = make_dataset(np.array([[[[8, 12, 100, 5, -1e30]]]], float), ibound=bounds)
    result = DrawdownService().calculate(pump, base, BaselineMapping({0:0}), 0)
    assert result.dtype == np.float64
    np.testing.assert_array_equal(result.mask, [[[False, False, True, True, True]]])
    np.testing.assert_array_equal(result.compressed(), [2., -2.])


def test_mapping_required_and_no_nearest(make_dataset):
    p = make_dataset(np.array([[[[9.]]], [[[8.]]]]))
    b = make_dataset(np.array([[[[10.]]]]))
    with pytest.raises(ValueError, match='BaselineMapping'):
        DrawdownService().calculate(p, b, None, 0)
    with pytest.raises(ValueError, match='no explicit'):
        DrawdownService().calculate(p, b, BaselineMapping({0:0}), 1)
    result = DrawdownService().calculate(p, b, BaselineMapping(steady_baseline_index=0), 1)
    assert result.item() == 2.


def test_float32_precision_is_exact_after_decoding(make_dataset):
    b = make_dataset(np.array([[[[123.3]]]], dtype=np.float64))
    p = make_dataset(np.array([[[[123.3]]]], dtype=np.float32))
    got = DrawdownService().calculate(p, b, BaselineMapping({0:0}), 0)
    assert got.item() == 123.3 - float(np.float32(123.3))


def test_invalid_mapping_rejected():
    with pytest.raises(ValueError):
        BaselineMapping()
    with pytest.raises(ValueError):
        BaselineMapping({0: 0}, steady_baseline_index=0)
    with pytest.raises(ValueError):
        BaselineMapping({-1: 0})
