"""Time series of one model cell and observed/simulated metrics (Stage 2).

Reads one layer per stored time step (never the full 4-D array), keeps dry,
inactive and missing values as NaN with an explicit status, and computes
drawdown only from an explicitly supplied baseline (Δh = baseline − head).
"""
from __future__ import annotations
from collections import OrderedDict
from dataclasses import dataclass
import csv
import numpy as np
from .masks import HeadValidity

STATUS_OK, STATUS_DRY, STATUS_INACTIVE, STATUS_MISSING = 'ok', 'dry', 'inactive', 'missing'
TIME_MATCH_RTOL = 1e-6   # documented tolerance for observed/simulated time matching


@dataclass(frozen=True)
class CellSeries:
    layer: int
    row: int
    column: int
    mode: str               # 'head', 'drawdown' or 'concentration' (MT3DMS)
    times: np.ndarray       # TOTIM of every stored step
    values: np.ndarray      # NaN where status != ok
    status: tuple
    time_unit: str
    units: str = 'm'
    source: str = ''
    reference: str | None = None

    @property
    def n_valid(self) -> int:
        return int(np.isfinite(self.values).sum())

    def label(self) -> str:
        name = quantity_name(self.mode)
        if self.mode == 'subsidence':
            return f'{name} | land surface R{self.row + 1} C{self.column + 1}'
        return f'{name} | L{self.layer + 1} R{self.row + 1} C{self.column + 1}'


def quantity_name(mode):
    return {'drawdown': 'Δh', 'concentration': 'Concentration', 'compaction': 'Compaction',
            'subsidence': 'Subsidence'}.get(mode, 'Head')


RAW_MODES = ('concentration', 'compaction', 'subsidence')   # values exactly as stored, own units


def _classify(value, ibound, meta):
    v = HeadValidity.classify(np.array([[[value]]], dtype=float), np.array([[[ibound]]]),
                              hdry=getattr(meta, 'hdry', None), hnoflo=getattr(meta, 'hnoflo', None),
                              screen_extreme_heads=(getattr(meta, 'quantity', None) or 'head') == 'head')
    if v.inactive[0, 0, 0]:
        return STATUS_INACTIVE
    if v.dry[0, 0, 0]:
        return STATUS_DRY
    if v.missing[0, 0, 0] or v.nonfinite[0, 0, 0]:
        return STATUS_MISSING
    return STATUS_OK


def _time_unit(pump):
    unit = getattr(pump.heads.time_axis, 'time_unit', None) or getattr(pump.metadata, 'time_unit', None)
    return str(getattr(unit, 'value', unit) or 'time').lower()


def cell_time_series(pump, layer, row, column, *, mode='head', baseline=None, mapping=None,
                     cancelled=None):
    """Series for 0-based (layer,row,column) over all stored time steps.

    ``cancelled`` is an optional callable; when it returns True the read stops
    and None is returned (used by the UI for last-request-wins).
    """
    grid = pump.grid
    if not (0 <= layer < grid.nlay and 0 <= row < grid.nrow and 0 <= column < grid.ncol):
        raise IndexError(f'cell L{layer + 1} R{row + 1} C{column + 1} outside the grid')
    if mode not in ('head', 'drawdown') + RAW_MODES:
        raise ValueError(f'unknown mode {mode!r}')
    if mode == 'drawdown' and (baseline is None or mapping is None):
        raise ValueError('drawdown needs a baseline; Head remains available')
    axis = pump.heads.time_axis
    n = len(axis)
    ib = int(np.asarray(pump.boundaries.ibound)[layer, row, column])
    times = np.array([axis.by_index(i).totim for i in range(n)], dtype=float)
    values = np.full(n, np.nan)
    status = []
    base_cache = {}
    for i in range(n):
        if cancelled is not None and cancelled():
            return None
        h = float(pump.heads.read_layer(i, layer)[row, column])
        st = _classify(h, ib, pump.metadata)
        val = h
        if st == STATUS_OK and mode == 'drawdown':
            j = mapping.baseline_index(i, pump, baseline)
            if j not in base_cache:
                b = float(baseline.heads.read_layer(j, layer)[row, column])
                bib = int(np.asarray(baseline.boundaries.ibound)[layer, row, column])
                base_cache[j] = (b, _classify(b, bib, baseline.metadata))
            b, bst = base_cache[j]
            st = STATUS_OK if bst == STATUS_OK else STATUS_MISSING
            val = b - h
        status.append(st)
        if st == STATUS_OK:
            values[i] = val
    return CellSeries(layer, row, column, mode, times, values, tuple(status), _time_unit(pump),
                      (getattr(pump.metadata, 'quantity_units', None) or 'model units') if mode in RAW_MODES else 'm',
                      str(getattr(pump.heads, 'path', '') or ''),
                      baseline.metadata.geometry_provenance.get('reference_label','User-supplied reference heads') if mode=='drawdown' else None)


class SeriesCache:
    """LRU cache keyed by (project, cell, mode, baseline)."""

    def __init__(self, size=64):
        self.size, self._d = size, OrderedDict()

    @staticmethod
    def key(pump, layer, row, column, mode, baseline):
        return (id(pump), str(getattr(pump.heads, 'path', '')), layer, row, column, mode,
                id(baseline) if mode == 'drawdown' else None)

    def get(self, key):
        if key in self._d:
            self._d.move_to_end(key)
            return self._d[key]
        return None

    def put(self, key, value):
        self._d[key] = value
        self._d.move_to_end(key)
        while len(self._d) > self.size:
            self._d.popitem(last=False)

    def clear(self):
        self._d.clear()


def match_pairs(sim_times, sim_values, obs_times, obs_values, rtol=TIME_MATCH_RTOL):
    """Pairs at coinciding times only (|Δt| <= rtol·max(1,|t|)); no nearest-day, no extrapolation."""
    st = np.asarray(sim_times, float); sv = np.asarray(sim_values, float)
    ot = np.asarray(obs_times, float); ov = np.asarray(obs_values, float)
    out = []
    for t, o in zip(ot, ov):
        if not np.isfinite(o):
            continue
        j = np.flatnonzero(np.abs(st - t) <= rtol * max(1.0, abs(t)))
        if len(j) and np.isfinite(sv[j[0]]):
            out.append((float(t), float(sv[j[0]]), float(o)))
    return out


def fit_metrics(pairs):
    """RMSE, MAE, Bias (simulated − observed) and N; None values if no pairs."""
    if not pairs:
        return {'rmse': None, 'mae': None, 'bias': None, 'n': 0}
    d = np.array([s - o for _, s, o in pairs])
    return {'rmse': float(np.sqrt(np.mean(d ** 2))), 'mae': float(np.mean(np.abs(d))),
            'bias': float(np.mean(d)), 'n': int(len(d))}


def write_series_csv(path, series, observed_times=None, observed_values=None):
    """CSV with provenance comment lines; missing values written empty, never 0."""
    obs = {}
    if observed_times is not None:
        for t, v in zip(observed_times, observed_values):
            obs[float(t)] = v
    quantity = {'drawdown': 'drawdown_m'}.get(series.mode, series.mode if series.mode in RAW_MODES else 'head_m')
    if series.mode in RAW_MODES:
        quantity += f'_{series.units.replace(" ", "_")}'
    with open(path, 'w', newline='', encoding='utf-8') as fh:
        fh.write(f'# Pump Viewer cell time series | {series.label()} | source {series.source}\n')
        fh.write(f'# time unit {series.time_unit}; missing values are empty; drawdown = baseline - head\n')
        if series.reference:
            fh.write(f'# {series.reference}\n')
        if series.mode in ('compaction', 'subsidence'):
            fh.write('# values exactly as stored in the source; sign convention and incremental/cumulative '
                     'type not confirmed\n')
            where = 'land surface (no layer)' if series.mode == 'subsidence' else f'layer L{series.layer + 1}'
            fh.write(f'# quantity {series.mode} | units {series.units} | {where} | '
                     f'row {series.row + 1} | column {series.column + 1}\n')
        w = csv.writer(fh)
        w.writerow(['totim', quantity, 'status', 'observed_m'])
        for t, v, s in zip(series.times, series.values, series.status):
            o = obs.get(float(t))
            fmt = '.9g' if series.mode in ('compaction', 'subsidence') else '.6f'   # float32 round-trip (small values)
            w.writerow([f'{t:g}', '' if not np.isfinite(v) else format(v, fmt), s,
                        '' if o is None or not np.isfinite(o) else f'{o:.6f}'])
    return path
