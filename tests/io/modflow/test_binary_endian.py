import numpy as np
import pytest
from pump_viewer.io.modflow import BinaryHeadProbe, ModflowBinaryHeadSource


@pytest.mark.parametrize('endian,name', [('<', 'little'), ('>', 'big')])
@pytest.mark.parametrize('precision', ['single', 'double'])
@pytest.mark.parametrize('markers', ['none', 'combined', 'split'])
def test_endian_precision_and_framing(write_heads, records, endian, name, precision, markers):
    path = write_heads(records, endian=endian, precision=precision, markers=markers)
    result = BinaryHeadProbe(expected_nlay=3).probe(path)
    assert (result.format.endian, result.format.precision, result.format.markers) == (name, precision, markers)
    with ModflowBinaryHeadSource(path, nlay=3) as source:
        np.testing.assert_array_equal(source.read_frame(0), np.stack([r['data'] for r in records]))
