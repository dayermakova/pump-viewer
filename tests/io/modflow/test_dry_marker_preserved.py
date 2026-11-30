import numpy as np
from pump_viewer.io.modflow import ModflowBinaryHeadSource


def test_hdry_is_not_transformed(write_heads, records):
    records[0]['data'][0, 1] = -1e30
    path = write_heads(records)
    with ModflowBinaryHeadSource(path, nlay=3) as source:
        original = np.float32(-1e30)
        assert source.read_layer(0, 0)[0, 1] == original
        assert source.read_frame(0)[0, 0, 1] == original
        assert not np.isnan(source.read_frame(0)[0, 0, 1])
