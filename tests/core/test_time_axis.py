import pytest
from pump_viewer.core import TimeAxis, TimePoint, TimeUnit, IncompleteDatasetError


def test_two_periods_duplicate_totim():
    axis = TimeAxis((TimePoint(0, 0, 1, 1, 0),
                     TimePoint(1, 0, 2, 2, 1),
                     TimePoint(0, 1, 0, 2, 2),
                     TimePoint(1, 1, 1, 3, 3)), TimeUnit.DAYS)
    assert axis.by_index(2).kstp == 0 and axis.by_index(2).kper == 1
    assert [p.sequence_id for p in axis.find_totim(2)] == [1, 2]
    assert axis.nearest_totim(2.4).sequence_id == 1
    assert axis.find_totim(999) == []
    for i in [-1, 4]:
        with pytest.raises(IndexError):
            axis.by_index(i)
    with pytest.raises(IndexError):
        axis.nearest_totim(4)


def test_duplicate_sequence_rejected():
    with pytest.raises(IncompleteDatasetError, match="duplicate sequence_id"):
        TimeAxis((TimePoint(0, 0, 1, 1, 0), TimePoint(1, 0, 2, 2, 0)))


def test_empty_axis_and_negative_indices_rejected():
    with pytest.raises(IncompleteDatasetError):
        TimeAxis(())
    with pytest.raises(IncompleteDatasetError):
        TimeAxis((TimePoint(-1, 0, 1, 1, 0),))
