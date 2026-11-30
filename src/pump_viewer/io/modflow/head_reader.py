"""Disk-backed random-access MODFLOW structured head source."""
from __future__ import annotations

import os
from pathlib import Path
import numpy as np
from numpy.typing import NDArray

from pump_viewer.core import HeadDataSource, TimeAxis, TimeUnit
from .binary_probe import BinaryHeadProbe, BinaryHeadError, ProbeResult
from .head_index import HeadRecordIndex, IncompleteFrameError


class ModflowBinaryHeadSource:
    """Load only requested layers, never modify HDRY or other raw values.

    ``nlay`` should come from DIS/PMWIN metadata; otherwise inferred from the
    highest ILAY observed (cannot detect globally absent higher layers).
    """

    def __init__(self, path: str | os.PathLike[str], *, nlay: int | None = None,
                 nrow: int | None = None, ncol: int | None = None,
                 time_unit: TimeUnit = TimeUnit.UNKNOWN, expected_text: str = 'HEAD',
                 strict: bool = True):
        if not isinstance(time_unit, TimeUnit):
            raise ValueError('time_unit must be a core TimeUnit')
        self.path = Path(path)
        result = BinaryHeadProbe(expected_text=expected_text, expected_nlay=nlay,
                                 expected_nrow=nrow, expected_ncol=ncol).probe(self.path)
        self.index = HeadRecordIndex(result, nlay=nlay)
        self._time_axis = self.index.time_axis(time_unit)
        self.strict = bool(strict)
        # Keep an open handle, avoid mapping the entire file into RAM.
        self._file = self.path.open('rb')

    @property
    def time_axis(self) -> TimeAxis:
        return self._time_axis

    @property
    def shape(self) -> tuple[int, int, int]:
        return (self.index.nlay, self.index.nrow, self.index.ncol)

    def _read_record(self, record) -> NDArray:
        if self._file.closed:
            raise ValueError('binary-head source is closed')
        self._file.seek(record.data_offset)
        data = self._file.read(record.data_nbytes)
        if len(data) != record.data_nbytes:
            raise BinaryHeadError(f'truncated data on read at offset {record.data_offset}')
        return np.frombuffer(data, dtype=np.dtype(self.index.format.float_dtype)).reshape(
            self.index.nrow, self.index.ncol).astype(
                np.float32 if self.index.format.precision == 'single' else np.float64, copy=True)

    def read_layer(self, time_index: int, layer: int) -> NDArray:
        frame = self.index.frame(time_index)
        if type(layer) is not int or not 0 <= layer < self.index.nlay:
            raise IndexError(f'head layer {layer!r} outside [0, {self.index.nlay})')
        return self._read_record(frame.layer(layer))

    def read_frame(self, time_index: int) -> NDArray:
        frame = self.index.frame(time_index)
        if not frame.complete:
            raise IncompleteFrameError(f'INCOMPLETE_FRAME: output {time_index} missing layers {frame.missing_layers}')
        # Non-strict mode still never fabricates absent head values.
        return np.stack([self._read_record(frame.layer(k)) for k in range(self.index.nlay)], axis=0)

    def close(self) -> None:
        self._file.close()

    def __enter__(self) -> 'ModflowBinaryHeadSource':
        return self

    def __exit__(self, *exc_info) -> None:
        self.close()
