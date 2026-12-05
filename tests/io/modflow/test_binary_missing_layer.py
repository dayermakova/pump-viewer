import pytest
import numpy as np
from pump_viewer.io.modflow import ModflowBinaryHeadSource, IncompleteFrameError


def test_incomplete_frame_never_fabricated(write_heads, records):
    path = write_heads(records[:2])
    with ModflowBinaryHeadSource(path, nlay=3) as source:
        assert source.index.frames[0].status == 'INCOMPLETE_FRAME'
        assert source.index.frames[0].missing_layers == (2,)
        np.testing.assert_array_equal(source.read_layer(0, 1), records[1]['data'].astype('f4'))
        with pytest.raises(IncompleteFrameError, match='INCOMPLETE_FRAME'):
            source.read_frame(0)
        with pytest.raises(IncompleteFrameError):
            source.read_layer(0, 2)


def test_missing_middle_layer(write_heads, records):
    path = write_heads([records[0], records[2]])
    with ModflowBinaryHeadSource(path, nlay=3, strict=False) as source:
        assert source.index.incomplete_frames[0].missing_layers == (1,)
        with pytest.raises(IncompleteFrameError):
            source.read_frame(0)
