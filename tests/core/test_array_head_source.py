import numpy as np
import pytest
from pump_viewer.core import ArrayHeadSource, TimeAxis, TimePoint, TimeUnit, DimensionMismatchError


def axis():
    return TimeAxis((TimePoint(0, 0, 1, 1, 0), TimePoint(1, 0, 2, 2, 1)), TimeUnit.DAYS)


def test_frame_layer_and_copy():
    data = np.arange(2 * 3 * 4 * 2, dtype=np.float32).reshape(2, 3, 4, 2)
    source = ArrayHeadSource(data, axis())
    frame = source.read_frame(1)
    assert frame.shape == (3, 4, 2) and frame.dtype == np.float64
    np.testing.assert_array_equal(frame, data[1])
    np.testing.assert_array_equal(source.read_layer(1, 2), data[1, 2])
    frame[:] = 0
    assert source.read_frame(1)[0, 0, 0] == 24
    source.close()
    source.close()
    with pytest.raises(IndexError):
        source.read_layer(0, 3)


def test_wrong_time_count_and_shape():
    with pytest.raises(DimensionMismatchError):
        ArrayHeadSource(np.zeros((3, 3, 4, 2)), axis())
    with pytest.raises(DimensionMismatchError):
        ArrayHeadSource(np.zeros((3, 4, 2)), axis())
