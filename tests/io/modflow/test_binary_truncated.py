import pytest
from pump_viewer.io.modflow import BinaryHeadProbe, BinaryHeadError


def test_truncated_last_header(write_heads, records):
    path = write_heads(records)
    path.write_bytes(path.read_bytes() + b'\x01\x00\x00')
    with pytest.raises(BinaryHeadError, match='truncated'):
        BinaryHeadProbe().probe(path)


def test_truncated_payload(write_heads, records):
    path = write_heads(records)
    path.write_bytes(path.read_bytes()[:-3])
    with pytest.raises(BinaryHeadError, match='truncated'):
        BinaryHeadProbe().probe(path)
