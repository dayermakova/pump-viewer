"""Fixed drawdown ranges for UI/CLI: by layer, global or manual."""
from __future__ import annotations
from dataclasses import dataclass
import numpy as np
from pump_viewer.analysis.work import checkpoint
from pump_viewer.analysis import DrawdownService


@dataclass(frozen=True)
class DrawdownScaleRanges:
    global_range: tuple[float, float] | None
    layer_ranges: tuple[tuple[float, float] | None, ...]
    percentile: float
    value_count: int
    exact_global_range: tuple[float, float] | None = None
    exact_layer_ranges: tuple[tuple[float, float] | None, ...] = ()


def _finite_range(values: np.ndarray, percentile: float) -> tuple[float, float] | None:
    arr = np.asarray(values, dtype=np.float64)
    if arr.size == 0:
        return None
    if not np.isfinite(percentile) or percentile <= 0 or percentile > 100:
        raise ValueError('percentile must be within (0, 100]')
    if percentile >= 100:
        low = float(np.min(arr))
        high = float(np.max(arr))
    else:
        tail = (100.0 - float(percentile)) * 0.5
        low = float(np.percentile(arr, tail))
        high = float(np.percentile(arr, 100.0 - tail))
    return (low, high)


def scan_drawdown_ranges(pumping, baseline, mapping, *, percentile: float = 100.0,
                         service: DrawdownService | None = None) -> DrawdownScaleRanges:
    """Scan drawdown over all saved times.

    For percentile < 100, values are accumulated per layer to compute a robust
    central interval. This keeps UI semantics simple and deterministic.
    """
    service = service or DrawdownService()
    report = service.validate_pair(pumping, baseline)
    if not report.ok:
        raise ValueError('incompatible pair: ' + '; '.join(report.violations))
    nlay = pumping.grid.nlay
    use_percentile = float(percentile)
    if not np.isfinite(use_percentile) or use_percentile <= 0 or use_percentile > 100:
        raise ValueError('percentile must be within (0, 100]')
    if use_percentile >= 100.0:
        global_low = None
        global_high = None
        layer_lows = np.full(nlay, np.inf, dtype=float)
        layer_highs = np.full(nlay, -np.inf, dtype=float)
        total = 0
        for index in range(len(pumping.heads.time_axis)):
            checkpoint()
            frame = service.calculate(pumping, baseline, mapping, index)
            data = np.ma.getdata(frame)
            mask = ~np.ma.getmaskarray(frame)
            for k in range(nlay):
                layer_values = np.asarray(data[k][mask[k]], dtype=np.float64)
                if not layer_values.size:
                    continue
                total += int(layer_values.size)
                lo = float(np.min(layer_values))
                hi = float(np.max(layer_values))
                layer_lows[k] = min(layer_lows[k], lo)
                layer_highs[k] = max(layer_highs[k], hi)
                global_low = lo if global_low is None else min(global_low, lo)
                global_high = hi if global_high is None else max(global_high, hi)
        layer_ranges = tuple(
            (float(lo), float(hi)) if np.isfinite(lo) else None
            for lo, hi in zip(layer_lows, layer_highs)
        )
        global_range = None if global_low is None else (float(global_low), float(global_high))
        return DrawdownScaleRanges(global_range, layer_ranges, 100.0, total, global_range, layer_ranges)

    buckets = [[] for _ in range(nlay)]
    exact_lows = np.full(nlay, np.inf, dtype=np.float64)
    exact_highs = np.full(nlay, -np.inf, dtype=np.float64)
    total = 0
    for index in range(len(pumping.heads.time_axis)):
        checkpoint()
        frame = service.calculate(pumping, baseline, mapping, index)
        data = np.ma.getdata(frame)
        mask = ~np.ma.getmaskarray(frame)
        for k in range(nlay):
            layer_values = np.asarray(data[k][mask[k]], dtype=np.float64)
            if not layer_values.size:
                continue
            exact_lows[k] = min(exact_lows[k], float(np.min(layer_values)))
            exact_highs[k] = max(exact_highs[k], float(np.max(layer_values)))
            buckets[k].append(layer_values.astype(np.float32, copy=False))
            total += int(layer_values.size)
    layer_ranges = []
    flattened = []
    for pieces in buckets:
        if pieces:
            merged = np.concatenate(pieces)
            flattened.append(merged)
            layer_ranges.append(_finite_range(merged, use_percentile))
        else:
            layer_ranges.append(None)
    if flattened:
        global_values = np.concatenate(flattened)
        global_range = _finite_range(global_values, use_percentile)
    else:
        global_range = None
    exact_layer_ranges = tuple(
        (float(lo), float(hi)) if np.isfinite(lo) else None
        for lo, hi in zip(exact_lows, exact_highs)
    )
    exact_global_range = None
    available = [r for r in exact_layer_ranges if r is not None]
    if available:
        exact_global_range = (min(r[0] for r in available), max(r[1] for r in available))
    return DrawdownScaleRanges(global_range, tuple(layer_ranges), use_percentile, total,
                              exact_global_range, exact_layer_ranges)


def choose_drawdown_range(ranges: DrawdownScaleRanges | None, *, mode: str,
                          layer_index: int, manual: tuple[float, float] | None = None):
    if mode == 'manual':
        if manual is None:
            return None
        lo, hi = float(manual[0]), float(manual[1])
        return (lo, hi) if lo <= hi else (hi, lo)
    if ranges is None:
        return None
    if mode == 'global':
        return ranges.global_range
    if mode == 'layer':
        if not (0 <= int(layer_index) < len(ranges.layer_ranges)):
            return None
        return ranges.layer_ranges[int(layer_index)]
    raise ValueError('mode must be layer, global or manual')
