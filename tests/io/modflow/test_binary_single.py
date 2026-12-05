import numpy as np
from pump_viewer.core import HeadDataSource, TimeUnit
from pump_viewer.io.modflow import ModflowBinaryHeadSource, BinaryHeadProbe


def test_single_and_core_protocol(write_heads, records):
    path = write_heads(records)
    result = BinaryHeadProbe(expected_nlay=3).probe(path)
    assert (result.format.precision, result.format.endian, result.format.markers) == ('single', 'little', 'none')
    with ModflowBinaryHeadSource(path, nlay=3) as source:
        assert isinstance(source, HeadDataSource)
        assert source.time_axis.unit == TimeUnit.UNKNOWN
        assert source.shape == (3, 2, 3)
        expected = np.stack([r['data'] for r in records]).astype(np.float32)
        np.testing.assert_array_equal(source.read_frame(0), expected)
        np.testing.assert_array_equal(source.read_layer(0, 2), expected[2])
        assert source.read_frame(0).dtype == np.float32
