import numpy as np
import pytest
from pump_viewer.analysis import BaselineMapping, ScaleScanner, summarize


def test_global_scale_ignores_dry_and_inactive_and_keeps_negative(make_dataset):
    bounds = np.array([[[1,1,-1,0]]])
    p = make_dataset(np.array([[[[8.,12.,9.,-1e30]]],
                               [[[6.,-1e30,11.,999999.]]]]), ibound=bounds)
    b = make_dataset(np.array([[[[10.,10.,10.,10.]]]]), ibound=bounds)
    result = ScaleScanner().scan(p,b,BaselineMapping(steady_baseline_index=0))
    assert (result.minimum, result.maximum, result.valid_cell_count) == (-2.,4.,5)
    assert result.scanned_frames == 2
    assert result.skipped_frames == 0


def test_empty_mask_and_one_sided_info(make_dataset):
    b = make_dataset(np.array([[[[10.,10.]]]]))
    p = make_dataset(np.array([[[[-1e30,-1e30]]],[[[8.,9.]]]]))
    result = ScaleScanner().scan(p,b,BaselineMapping(steady_baseline_index=0))
    assert (result.minimum, result.maximum, result.valid_cell_count) == (1.,2.,2)
    assert any('empty' in w for w in result.warnings)
    assert any('nonnegative' in w for w in result.warnings)


def test_incomplete_frame_skipped_explicitly(make_dataset):
    p = make_dataset(np.array([[[[9.]]], [[[8.]]]]))
    b = make_dataset(np.array([[[[10.]]]]))
    original = p.heads.read_frame
    def incomplete(index):
        if index == 1:
            raise RuntimeError('INCOMPLETE_FRAME: missing layer 0')
        return original(index)
    p.heads.read_frame = incomplete
    result = ScaleScanner().scan(p,b,BaselineMapping(steady_baseline_index=0))
    assert (result.minimum, result.maximum, result.valid_cell_count) == (1.,1.,1)
    assert result.skipped_frames == 1
    assert any('skipped' in w for w in result.warnings)


def test_missing_mapping_not_silently_skipped(make_dataset):
    p = make_dataset(np.array([[[[9.]]], [[[8.]]]]))
    b = make_dataset(np.array([[[[10.]]]]))
    with pytest.raises(ValueError, match='no explicit'):
        ScaleScanner().scan(p,b,BaselineMapping({0:0}))


def test_masked_statistics():
    stats = summarize(np.ma.array([[1., 100.],[-3., 0.]], mask=[[False,True],[False,True]]))
    assert (stats.minimum,stats.maximum,stats.count) == (-3.,1.,2)
