import numpy as np
from pump_viewer.core import TimeUnit
from pump_viewer.io.modflow import ModflowBinaryHeadSource


def test_stress_periods_and_raw_indices(write_heads, records):
    entries = []
    for kper, kstp, pertim, totim in [(1, 1, 2., 2.), (1, 2, 4., 4.),
                                       (2, 1, 1., 5.), (2, 2, 2., 6.)]:
        entries += [dict(r, kper=kper, kstp=kstp, pertim=pertim, totim=totim) for r in records]
    path = write_heads(entries)
    with ModflowBinaryHeadSource(path, nlay=3, time_unit=TimeUnit.DAYS) as source:
        assert len(source.time_axis) == 4
        assert source.time_axis.unit == TimeUnit.DAYS
        assert [(p.kper, p.kstp, p.pertim, p.totim) for p in source.time_axis.points] == [
            (0, 0, 2, 2), (0, 1, 4, 4), (1, 0, 1, 5), (1, 1, 2, 6)]
        assert [p.sequence_id for p in source.time_axis.points] == list(range(4))
        np.testing.assert_array_equal(source.read_layer(3, 0), records[0]['data'].astype('f4'))
