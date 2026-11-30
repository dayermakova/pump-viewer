from pump_viewer.io.modflow import BinaryHeadProbe, HeadRecordIndex


def test_exact_offsets(write_heads, records):
    second = [dict(r, kstp=2, pertim=2., totim=2.) for r in records]
    path = write_heads(records + second)
    index = HeadRecordIndex(BinaryHeadProbe().probe(path), nlay=3)
    width = 44 + 2 * 3 * 4
    assert len(index.records) == 6
    assert len(index.frames) == 2
    for i, record in enumerate(index.records):
        assert record.header_offset == i * width
        assert record.data_offset == i * width + 44
        assert record.data_nbytes == 24
        assert record.ilay == i % 3
        assert (record.raw_kstp, record.raw_kper, record.raw_ilay) == (1 + i // 3, 1, i % 3 + 1)


def test_marker_offsets(write_heads, records):
    for markers, header_shift, stride in [('combined', 4, 44 + 24 + 8),
                                           ('split', 4, 44 + 24 + 16)]:
        path = write_heads(records, markers=markers, filename=markers + '.bin')
        index = HeadRecordIndex(BinaryHeadProbe().probe(path), nlay=3)
        assert [(r.header_offset, r.data_offset) for r in index.records] == [
            (i * stride + header_shift, i * stride + (48 if markers == 'combined' else 56))
            for i in range(3)]
