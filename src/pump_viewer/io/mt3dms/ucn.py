"""Streaming UCN reader on top of flopy.utils.binaryfile.UcnFile.

Frames are read one saved transport record at a time (``get_data(idx=…)``);
``get_alldata`` is never used. The transport time axis is the UCN's own
(TOTIM, KSTP, KPER, NTRANS) list, independent of the MODFLOW head axis.
"""
from __future__ import annotations
import threading
from pump_viewer.io.mapped import mapped_array, ArrayCache, cache_limit
from pump_viewer.analysis.work import checkpoint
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
        self._layer_cache=ArrayCache(cache_limit())
        self._offsets={}
        # Standard FloPy binary-layer index; unknown APIs fall back to the prior frame decoder.
        positions=getattr(self._ucn,"iposarray",None)
        names=set(rec.dtype.names or ())
        if positions is not None and len(positions)==len(rec) and {"totim","ilay","nrow","ncol"}<=names:
            dtype=np.dtype(self._ucn.realtype)
            end=Path(self.path).stat().st_size
            for r,offset in zip(rec,positions):
                k=int(r["ilay"])-1; t=float(r["totim"]); offset=int(offset)
                if not (0<=k<self.shape[0]) or (int(r["nrow"]),int(r["ncol"]))!=self.shape[1:] or offset<0 or offset+int(np.prod(self.shape[1:]))*dtype.itemsize>end:
                    self.close(); raise TransportFileError(f"UCN {Path(self.path).name} has invalid or truncated indexed payload")
                self._offsets.setdefault((t,k),[]).append((offset,dtype))
        # Indexed payload bounds were checked above. For unfamiliar readers, retain the previous check.
        try:
            if not self._offsets: self.read_frame(len(times) - 1)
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
        self._axis.by_index(time_index)
        if type(layer) is not int or not 0<=layer<self.shape[0]: raise IndexError(layer)
        checkpoint()
        candidates=self._offsets.get((self._totims[time_index],layer),[])
        if len(candidates)!=1: return self.read_frame(time_index)[layer]
        offset,dtype=candidates[0]
        with self._lock:
            if getattr(self._ucn.file,"closed",False): raise TransportFileError("UCN source is closed")
            data=self._layer_cache.get(offset)
            if data is not None: return data
            try:
                with Path(self.path).open("rb") as f:
                    data=mapped_array(f,offset,dtype,self.shape[1:]).astype(np.float64,copy=False)
            except (ValueError,OSError) as exc: raise TransportFileError(str(exc)) from exc
            self._layer_cache.put(offset,data); return data

    def close(self):
        try:
            if hasattr(self,"_layer_cache"): self._layer_cache.clear()
            self._ucn.close()
        except Exception:
            pass


def open_component(component, grid_shape=None, time_unit=TimeUnit.UNKNOWN):
    return UcnComponentSource(component.path, grid_shape, time_unit)
