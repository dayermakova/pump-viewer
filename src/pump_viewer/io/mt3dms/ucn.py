"""Streaming UCN reader on top of flopy.utils.binaryfile.UcnFile.

Frames are read one saved transport record at a time (``get_data(idx=…)``);
``get_alldata`` is never used. The transport time axis is the UCN's own
(TOTIM, KSTP, KPER, NTRANS) list, independent of the MODFLOW head axis.
"""
from __future__ import annotations
import threading
from pathlib import Path
import numpy as np
from pump_viewer.core import TimeAxis, TimePoint, TimeUnit
from .model import TransportFileError


class UcnComponentSource:
    """HeadDataSource-compatible view of one UCN file (values are concentrations)."""

    def __init__(self, path, grid_shape=None, time_unit=TimeUnit.UNKNOWN):
        from flopy.utils.binaryfile import UcnFile
        self.path = str(path)
        if not Path(self.path).is_file():
            raise TransportFileError(f'UCN file not found: {self.path}')
        if Path(self.path).stat().st_size == 0:
            raise TransportFileError(f'UCN file is empty: {self.path}')
        try:
            self._ucn = UcnFile(self.path, precision='auto')
            rec = self._ucn.recordarray
        except Exception as exc:  # flopy raises various errors on bad headers
            raise TransportFileError(f'cannot read UCN {Path(self.path).name}: {type(exc).__name__}: {exc}') from exc
        if rec is None or len(rec) == 0:
            raise TransportFileError(f'UCN {Path(self.path).name} has no concentration records')
        self.shape = (int(self._ucn.nlay), int(self._ucn.nrow), int(self._ucn.ncol))
        if grid_shape is not None and tuple(grid_shape) != self.shape:
            raise TransportFileError(
                f'UCN grid {self.shape} (layers, rows, columns) does not match the MODFLOW grid {tuple(grid_shape)}')
        self._lock = threading.Lock()
        # One saved record per time = one layer block per layer; group by totim order.
        times = []
        seen = {}
        for r in rec:
            key = (int(r['ntrans']), int(r['kstp']), int(r['kper']), float(r['totim']))
            if key not in seen:
                seen[key] = len(times)
                times.append(key)
        self.header_text = rec['text'][0].decode(errors='replace').strip() if isinstance(rec['text'][0], bytes) \
            else str(rec['text'][0]).strip()
        self.records = times
        points = []
        for i, (ntrans, kstp, kper, totim) in enumerate(times):
            points.append(TimePoint(max(kstp - 1, 0), max(kper - 1, 0), float(totim), float(totim), i))
        try:
            self._axis = TimeAxis(tuple(points), time_unit)
        except Exception as exc:
            raise TransportFileError(f'UCN time records are inconsistent: {exc}') from exc
        self._totims = [t[3] for t in times]
        # Truncated file check: the last record must be readable.
        try:
            self.read_frame(len(times) - 1)
        except TransportFileError:
            raise
        except Exception as exc:
            raise TransportFileError(f'UCN {Path(self.path).name} is truncated or corrupt: {exc}') from exc

    @property
    def time_axis(self):
        return self._axis

    def ntrans(self, index):
        return self.records[index][0]

    def read_frame(self, time_index):
        self._axis.by_index(time_index)
        with self._lock:
            try:
                data = self._ucn.get_data(totim=self._totims[time_index])
            except Exception as exc:
                raise TransportFileError(f'cannot read UCN record {time_index + 1}: {exc}') from exc
        a = np.array(data, dtype=np.float64, copy=True)
        if a.shape != self.shape:
            raise TransportFileError(f'UCN record {time_index + 1} has shape {a.shape}, expected {self.shape}')
        return a

    def read_layer(self, time_index, layer):
        return self.read_frame(time_index)[layer]

    def close(self):
        try:
            self._ucn.close()
        except Exception:
            pass


def open_component(component, grid_shape=None, time_unit=TimeUnit.UNKNOWN):
    return UcnComponentSource(component.path, grid_shape, time_unit)
