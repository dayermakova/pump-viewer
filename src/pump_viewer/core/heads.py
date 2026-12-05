"""Source interface and a memory-backed fixture implementation."""

from typing import Protocol, runtime_checkable
import numpy as np
from numpy.typing import NDArray
from .errors import DimensionMismatchError
from .time_axis import TimeAxis


@runtime_checkable
class HeadDataSource(Protocol):
    @property
    def time_axis(self) -> TimeAxis: ...

    def read_frame(self, time_index: int) -> NDArray: ...

    def read_layer(self, time_index: int, layer: int) -> NDArray: ...

    def close(self) -> None: ...


class ArrayHeadSource:
    """Accept (time, layer, row, col), preserve raw head values.

    Output is an independent float64 array, so callers cannot mutate the source.
    """

    def __init__(self, data: NDArray, time_axis: TimeAxis):
        frames = np.asarray(data)
        if frames.ndim != 4:
            raise DimensionMismatchError(f"head array requires (time, layer, row, col), got {frames.shape}")
        if frames.dtype.kind not in "iuf":
            raise DimensionMismatchError(f"head array must contain numeric values, got {frames.dtype}")
        if frames.shape[0] != len(time_axis):
            raise DimensionMismatchError(f"head array time dimension {frames.shape[0]} != time axis {len(time_axis)}")
        if any(dim == 0 for dim in frames.shape[1:]):
            raise DimensionMismatchError(f"head array has empty spatial dimension: {frames.shape}")
        self._frames = np.array(frames, dtype=np.float64, copy=True)
        self._time_axis = time_axis

    @property
    def time_axis(self) -> TimeAxis:
        return self._time_axis

    def read_frame(self, time_index: int) -> NDArray:
        self._time_axis.by_index(time_index)
        return self._frames[time_index].copy()

    def read_layer(self, time_index: int, layer: int) -> NDArray:
        self._time_axis.by_index(time_index)
        if isinstance(layer, bool) or not isinstance(layer, int) or not 0 <= layer < self._frames.shape[1]:
            raise IndexError(f"head layer {layer!r} outside [0, {self._frames.shape[1]})")
        return self._frames[time_index, layer].copy()

    def close(self) -> None:
        """No file handles are owned by an in-memory source."""
