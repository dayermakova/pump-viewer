import struct
import pytest
from pump_viewer.io.modflow import BinaryHeadError, BinaryHeadProbe


def test_unknown_text(write_heads, records):
    path = write_heads([dict(records[0], text='DRAWDOWN')])
    with pytest.raises(BinaryHeadError, match='TEXT'):
        BinaryHeadProbe().probe(path)


def test_corrupted_dimension(write_heads, records):
    path = write_heads(records)
    data = bytearray(path.read_bytes())
    struct.pack_into('<i', data, 32, 0)  # NCOL starts at byte 32 in single header
    path.write_bytes(data)
    with pytest.raises(BinaryHeadError, match='NROW/NCOL|NCOL'):
        BinaryHeadProbe().probe(path)


def test_corrupted_marker(write_heads, records):
    path = write_heads(records, markers='combined')
    data = bytearray(path.read_bytes())
    struct.pack_into('<i', data, 0, 7)
    path.write_bytes(data)
    with pytest.raises(BinaryHeadError):
        BinaryHeadProbe().probe(path)
