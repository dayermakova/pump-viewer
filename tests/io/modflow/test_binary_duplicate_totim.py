from pump_viewer.io.modflow import ModflowBinaryHeadSource


def test_identical_totim_different_steps_not_collapsed(write_heads, records):
    second = [dict(r, kstp=2, pertim=1., totim=1.) for r in records]
    path = write_heads(records + second)
    with ModflowBinaryHeadSource(path, nlay=3) as source:
        assert len(source.time_axis) == 2
        assert len(source.time_axis.find_totim(1.)) == 2
        assert [p.sequence_id for p in source.time_axis.points] == [0, 1]


def test_identical_header_repeated_output_not_collapsed(write_heads, records):
    path = write_heads(records + records)
    with ModflowBinaryHeadSource(path, nlay=3) as source:
        assert len(source.index.frames) == 2
        assert source.index.times == (1., 1.)
