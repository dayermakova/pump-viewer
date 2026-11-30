import numpy as np
from pump_viewer.io.modflow import BinaryHeadProbe, ModflowBinaryHeadSource


def test_double_not_single(write_heads, records):
    records[0]['data'][0, 0] = 1.234567891234
    path = write_heads(records, precision='double')
    assert BinaryHeadProbe().probe(path).format.precision == 'double'
    with ModflowBinaryHeadSource(path, nlay=3) as source:
        assert source.read_frame(0).dtype == np.float64
        assert source.read_layer(0, 0)[0, 0] == records[0]['data'][0, 0]


def test_optional_flopy_roundtrip(write_heads, records):
    import pytest
    flopy = pytest.importorskip('flopy')
    path = write_heads(records, precision='double')
    reference = flopy.utils.HeadFile(str(path), precision='double')
    with ModflowBinaryHeadSource(path, nlay=3) as source:
        np.testing.assert_array_equal(source.read_frame(0), reference.get_data(kstpkper=(0, 0)))
    reference.close()
