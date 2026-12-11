"""Disk-backed random-access MODFLOW structured head source."""
from __future__ import annotations

import os
from threading import RLock
from pump_viewer.analysis.work import checkpoint
from pump_viewer.io.mapped import ArrayCache, cache_limit, mapped_array
from pathlib import Path
import numpy as np
from numpy.typing import NDArray

from pump_viewer.core import HeadDataSource, TimeAxis, TimeUnit
from .binary_probe import BinaryHeadProbe, BinaryHeadError, ProbeResult
from pump_viewer.core.source_identity import signature
from .head_index import HeadRecordIndex, IncompleteFrameError


class ModflowBinaryHeadSource:
    """Load only requested layers, never modify HDRY or other raw values.

    ``nlay`` should come from DIS/PMWIN metadata; otherwise inferred from the
    highest ILAY observed (cannot detect globally absent higher layers).
    """

    def __init__(self, path: str | os.PathLike[str], *, nlay: int | None = None,
                 nrow: int | None = None, ncol: int | None = None,
                 time_unit: TimeUnit = TimeUnit.UNKNOWN, expected_text: str = 'HEAD',
                 strict: bool = True, cache_bytes: int | None = None):
        if not isinstance(time_unit, TimeUnit):
            raise ValueError('time_unit must be a core TimeUnit')
        self.path = Path(path).absolute()
        self._identity = signature(self.path.stat())
        result = BinaryHeadProbe(expected_text=expected_text, expected_nlay=nlay,
                                 expected_nrow=nrow, expected_ncol=ncol).probe(self.path)
        self.index = HeadRecordIndex(result, nlay=nlay)
        self._time_axis = self.index.time_axis(time_unit)
        self.strict = bool(strict)
        self._lock = RLock()
        self.cache = ArrayCache(cache_limit() if cache_bytes is None else cache_bytes)
        self.disk_reads = 0
        self.disk_bytes = 0
        # Keep an open handle, map only individual payloads.
        self._file = self.path.open('rb')
        try:
            self.assert_source_identity()
        except BaseException:
            self._file.close()
            raise

    def assert_source_identity(self):
        with self._lock:
            if self._file.closed or signature(os.fstat(self._file.fileno())) != self._identity or signature(self.path.stat()) != self._identity:
                raise BinaryHeadError('HEAD source changed; reopen the model.')

    @property
    def time_axis(self) -> TimeAxis:
        return self._time_axis

    @property
    def shape(self) -> tuple[int, int, int]:
        return (self.index.nlay, self.index.nrow, self.index.ncol)

    def validate_index(self, shape):
        """Validate the immutable binary layout without decoding every payload.

        The probe has already checked every header, record length and Fortran
        marker. Numeric payload type and dimensions follow from that layout.
        Individual payload reads still check the file size and preserve raw values.
        """
        if self.shape != tuple(shape) or self.index.incomplete_frames:
            raise BinaryHeadError('HEAD shape mismatch or incomplete saved frame')
        self.time_axis.validate()
        with self._lock:
            if self._file.closed:
                raise BinaryHeadError('binary-head source is closed')
            size = os.fstat(self._file.fileno()).st_size
            if any(r.data_offset + r.data_nbytes > size for r in self.index.records):
                raise BinaryHeadError('truncated HEAD payload')

    def _read_record(self, record) -> NDArray:
        checkpoint()
        with self._lock:
            if self._file.closed:
                raise ValueError('binary-head source is closed')
            if os.fstat(self._file.fileno()).st_size < record.data_offset + record.data_nbytes:
                raise BinaryHeadError(f'truncated data on read at offset {record.data_offset}')
            data = self.cache.get(record.data_offset)
            if data is not None: return data
            try:
                data = mapped_array(self._file,record.data_offset,self.index.format.float_dtype,
                                    (self.index.nrow,self.index.ncol))
            except ValueError as exc:
                raise BinaryHeadError(str(exc)) from exc
            self.disk_reads += 1
            self.disk_bytes += record.data_nbytes
            data = data.astype(np.float32 if self.index.format.precision == 'single' else np.float64,copy=False)
            self.cache.put(record.data_offset,data)
            return data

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
        result = np.empty(self.shape, dtype=np.float32 if self.index.format.precision == "single" else np.float64)
        for k in range(self.index.nlay):
            result[k] = self._read_record(frame.layer(k))
        return result

    def close(self) -> None:
        with self._lock:
            self.cache.clear()
            self._file.close()

    def __enter__(self) -> 'ModflowBinaryHeadSource':
        return self

    def __exit__(self, *exc_info) -> None:
        self.close()
