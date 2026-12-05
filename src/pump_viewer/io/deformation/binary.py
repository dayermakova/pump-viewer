"""Reader for MODFLOW array output (stream 'BINARY', ULASAV layout) of IBS / SUB / SWT.

Record = KSTP, KPER (int32), PERTIM, TOTIM (real), TEXT (16 chars), NCOL, NROW, ILAY (int32),
then NROW*NCOL reals. Same layout as MODFLOW head files; single or double precision is
detected from the first header. One saved step is read per request (no full-file load).
"""
from __future__ import annotations
import threading
from pathlib import Path
import numpy as np
from pump_viewer.core import TimeAxis, TimePoint, TimeUnit
from .model import (DeformationFileError, DeformationResult, LAYER_TEXTS, SURFACE_TEXTS,
                    COMPACTION, SUBSIDENCE)


def _hdr_dtype(real):
    return np.dtype([('kstp', '<i4'), ('kper', '<i4'), ('pertim', real), ('totim', real),
                     ('text', 'S16'), ('ncol', '<i4'), ('nrow', '<i4'), ('ilay', '<i4')])


def _plausible(h):
    t = h['text'].decode('ascii', 'replace')
    return (t.isprintable() and 0 < h['ncol'] < 100000 and 0 < h['nrow'] < 100000
            and 0 <= h['ilay'] < 10000 and h['kstp'] >= 1 and h['kper'] >= 1
            and np.isfinite(h['totim']) and h['totim'] >= 0)


def scan_records(path):
    """[(offset_of_data, header dict)] and precision; raises DeformationFileError."""
    p = Path(path)
    size = p.stat().st_size
    if size == 0:
        raise DeformationFileError(f'{p.name}: empty file')
    with open(p, 'rb') as fh:
        head = fh.read(64)
    precision = None
    for real, name in (('<f4', 'single'), ('<f8', 'double')):
        dt = _hdr_dtype(real)
        if len(head) >= dt.itemsize and _plausible(np.frombuffer(head[:dt.itemsize], dt)[0]):
            precision = name
            break
    if precision is None:
        raise DeformationFileError(f'{p.name}: not a MODFLOW binary array file (unrecognised header)')
    dt = _hdr_dtype('<f4' if precision == 'single' else '<f8')
    vsize = 4 if precision == 'single' else 8
    out = []
    with open(p, 'rb') as fh:
        pos = 0
        while pos < size:
            fh.seek(pos)
            raw = fh.read(dt.itemsize)
            if len(raw) < dt.itemsize:
                raise DeformationFileError(f'{p.name}: truncated header at byte {pos}')
            h = np.frombuffer(raw, dt)[0]
            if not _plausible(h):
                raise DeformationFileError(f'{p.name}: corrupt record header at byte {pos}')
            n = int(h['ncol']) * int(h['nrow']) * vsize
            data_at = pos + dt.itemsize
            if data_at + n > size:
                raise DeformationFileError(f'{p.name}: truncated array at byte {data_at}')
            out.append((data_at, dict(kstp=int(h['kstp']), kper=int(h['kper']), pertim=float(h['pertim']),
                                      totim=float(h['totim']), text=h['text'].decode('ascii').strip(),
                                      ncol=int(h['ncol']), nrow=int(h['nrow']), ilay=int(h['ilay']))))
            pos = data_at + n
    return out, precision


def build_result(path, records, precision, kind, text, grid_shape, source_units='m'):
    nlay, nrow, ncol = grid_shape
    steps, order = {}, []
    for off, h in records:
        if h['text'] != text:
            continue
        if (h['nrow'], h['ncol']) != (nrow, ncol):
            raise DeformationFileError(
                f'{Path(path).name}: "{text}" array is {h["nrow"]}×{h["ncol"]} (rows×columns), '
                f'MODFLOW grid is {nrow}×{ncol}')
        key = (h['kstp'], h['kper'], h['totim'])
        if key not in steps:
            steps[key] = (h['pertim'], {})
            order.append(key)
        layers = steps[key][1]
        if kind == COMPACTION and not 1 <= h['ilay'] <= nlay:
            raise DeformationFileError(f'{Path(path).name}: layer {h["ilay"]} outside 1..{nlay}')
        layers[h['ilay']] = off
    recs = [(k[0], k[1], steps[k][0], k[2], steps[k][1]) for k in order]
    present = sorted({l for r in recs for l in r[4]}) if kind == COMPACTION else ()
    return DeformationResult(kind, str(path), text, recs, tuple(grid_shape), precision,
                             tuple(present), source_units)


class DeformationSource:
    """HeadDataSource-compatible frames of one deformation quantity.

    compaction → (nlay, nrow, ncol), layers without a record are NaN (Missing, never 0);
    subsidence → stored in layer 1 of a (nlay, nrow, ncol) frame, other layers NaN, so the
    surface field is shown once and never copied to deeper layers. ``scale`` converts the
    *displayed* values (1000 for mm); the file is never modified.
    """

    def __init__(self, result, time_unit=TimeUnit.UNKNOWN, scale=1.0):
        self.result, self.scale = result, float(scale)
        self.path = result.path
        self._lock = threading.Lock()
        self._real = np.dtype('<f4' if result.precision == 'single' else '<f8')
        self._fh = open(result.path, 'rb')
        pts = [TimePoint(max(k - 1, 0), max(p - 1, 0), float(pt), float(t), i)
               for i, (k, p, pt, t, _l) in enumerate(result.records)]
        try:
            self._axis = TimeAxis(tuple(pts), time_unit)
        except Exception as exc:
            raise DeformationFileError(f'inconsistent time records: {exc}') from exc

    @property
    def time_axis(self):
        return self._axis

    def _read(self, off):
        nlay, nrow, ncol = self.result.shape
        with self._lock:
            self._fh.seek(off)
            a = np.fromfile(self._fh, self._real, nrow * ncol)
        if a.size != nrow * ncol:
            raise DeformationFileError('truncated array')
        return a.reshape(nrow, ncol).astype(np.float64)

    def read_raw(self, time_index):
        """Exactly the stored values (source units): (nlay,nrow,ncol) or (nrow,ncol)."""
        self._axis.by_index(time_index)
        nlay, nrow, ncol = self.result.shape
        layers = self.result.records[time_index][4]
        if self.result.kind == SUBSIDENCE:
            return self._read(next(iter(layers.values())))
        out = np.full((nlay, nrow, ncol), np.nan)
        for ilay, off in layers.items():
            out[ilay - 1] = self._read(off)
        return out

    def read_frame(self, time_index):
        raw = self.read_raw(time_index)
        if self.result.kind == SUBSIDENCE:
            nlay, nrow, ncol = self.result.shape
            out = np.full((nlay, nrow, ncol), np.nan)
            out[0] = raw
            raw = out
        return raw * self.scale

    def read_layer(self, time_index, layer):
        return self.read_frame(time_index)[layer]

    def close(self):
        try:
            self._fh.close()
        except Exception:
            pass
