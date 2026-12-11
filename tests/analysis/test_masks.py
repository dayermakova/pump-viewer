import numpy as np
import pytest
from pump_viewer.analysis import HeadValidity


def test_masks_and_constant_head():
    h = np.array([[[10., -1e30, np.nan, -999.99, 8., 9.]]])
    bounds = np.array([[[-1, 1, 1, 1, 0, 1]]])
    v = HeadValidity.classify(h, bounds, hdry=-1e30, hnoflo=-999.99)
    np.testing.assert_array_equal(v.valid, [[[True, False, False, False, False, True]]])
    assert v.dry[0, 0, 1] and v.nonfinite[0, 0, 2]
    assert v.missing[0, 0, 3] and v.inactive[0, 0, 4]


def test_float32_hdr_marker_roundtrip_and_no_broad_isclose():
    h = np.array([[[-1e30, -1e30 * (1. + 1e-5), -999.99]]], dtype=np.float32)
    h64 = h.astype(np.float64)
    v = HeadValidity.classify(h64, np.ones(h.shape, int), hdry=-1e30, hnoflo=-999.99)
    assert v.dry[0, 0, 0] and not v.dry[0, 0, 1]
    assert v.missing[0, 0, 2]


@pytest.mark.parametrize('dtype', [np.float32, np.float64])
def test_unknown_marker_extremes_are_missing_not_dry(dtype):
    h = np.array([[[-99999., -1e30, 1e30, -1e20, 1e20, -1e19, 1e19, 0.]]], dtype=dtype)
    raw = h.copy()
    v = HeadValidity.classify(h, np.ones_like(h, dtype=int))
    np.testing.assert_array_equal(v.valid, [[[True, False, False, False, False, True, True, True]]])
    assert not v.dry.any()
    np.testing.assert_array_equal(v.missing, ~v.valid)
    assert any('dryness unconfirmed' in w for w in v.warnings)
    np.testing.assert_array_equal(h, raw)


def test_confirmed_marker_and_other_extreme_are_distinct():
    h = np.array([[[-1e30, 1e30, -1234., 7.]]])
    v = HeadValidity.classify(h, np.ones_like(h, dtype=int), hdry=-1e30)
    np.testing.assert_array_equal(v.dry, [[[True, False, False, False]]])
    np.testing.assert_array_equal(v.missing, [[[False, True, False, False]]])
    v = HeadValidity.classify(h, np.ones_like(h, dtype=int), hdry=-1234.)
    assert v.dry[0,0,2] and not v.dry[0,0,0]
    # Other physical quantities retain their own marker-only policy.
    v = HeadValidity.classify(h, np.ones_like(h, dtype=int), screen_extreme_heads=False)
    assert v.valid.all()


def test_explicit_and_masked_missing():
    h = np.ma.array([[[2., 3.]]], mask=[[[True, False]]])
    v = HeadValidity.classify(h, np.ones((1,1,2), int), missing=np.array([[[False, True]]]))
    assert not v.valid.any()


def test_shape_rejected():
    with pytest.raises(ValueError):
        HeadValidity.classify(np.ones((1,1,1)), np.ones((1,2,1)))
