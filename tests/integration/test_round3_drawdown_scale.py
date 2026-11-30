"""Regression: selected-layer ranges cannot be dominated by another layer."""
import numpy as np
import pytest
from pump_viewer.analysis import BaselineMapping
from pump_viewer.core import (ArrayHeadSource, BoundaryConditions, GridTransform,
    ModelDataset, ModelMetadata, StructuredGrid, TimeAxis, TimePoint, TimeUnit)
from pump_viewer.ui.drawdown_scale import scan_drawdown_ranges, choose_drawdown_range


def _datasets():
    grid = StructuredGrid(2, 2, 2, np.full(2, 10.), np.full(2, 10.),
                          np.full((2, 2), 10.), np.stack([np.full((2, 2), 5.), np.zeros((2, 2))]))
    ibound = BoundaryConditions(np.ones(grid.shape, dtype=int))
    axis = TimeAxis((TimePoint(0, 0, 1., 1., 0), TimePoint(1, 0, 2., 2., 1)), TimeUnit.DAYS)
    baseline_axis = TimeAxis((TimePoint(0, 0, 0., 0., 0),), TimeUnit.DAYS)
    base_values = np.ones((1, 2, 2, 2), dtype=float) * 100
    heads = np.ones((2, 2, 2, 2), dtype=float) * 100
    heads[0, 0] = 97  # L1: 3 m at day 1
    heads[1, 0] = 94  # L1: 6 m at day 2
    heads[0, 1] = 50  # L2: 50 m at day 1
    heads[1, 1] = 20  # L2: 80 m at day 2
    metadata = ModelMetadata('scale-test', 'synthetic', 'm', TimeUnit.DAYS,
                             hdry=-1e30, hnoflo=-999.99)
    transform = GridTransform(grid)
    pump = ModelDataset(grid, transform, ibound, ArrayHeadSource(heads, axis), metadata)
    baseline = ModelDataset(grid, transform, ibound, ArrayHeadSource(base_values, baseline_axis), metadata)
    return pump, baseline, BaselineMapping(steady_baseline_index=0)


def test_layer_global_and_manual_are_separate_and_time_fixed():
    pump, base, mapping = _datasets()
    scales = scan_drawdown_ranges(pump, base, mapping)
    assert scales.layer_ranges[0] == (3., 6.)
    assert scales.layer_ranges[1] == (50., 80.)
    assert scales.global_range == (3., 80.)
    assert choose_drawdown_range(scales, mode='layer', layer_index=0) == (3., 6.)
    assert choose_drawdown_range(scales, mode='layer', layer_index=1) == (50., 80.)
    assert choose_drawdown_range(scales, mode='global', layer_index=0) == (3., 80.)
    assert choose_drawdown_range(scales, mode='manual', layer_index=0, manual=(7, -1)) == (-1., 7.)


def test_robust_percentile_does_not_change_original_values():
    pump, base, mapping = _datasets()
    before = pump.get_heads(1).copy()
    scales = scan_drawdown_ranges(pump, base, mapping, percentile=99.5)
    assert 3 <= scales.layer_ranges[0][0] < scales.layer_ranges[0][1] <= 6
    assert 50 <= scales.layer_ranges[1][0] < scales.layer_ranges[1][1] <= 80
    np.testing.assert_array_equal(pump.get_heads(1), before)


def test_percentile_invalid():
    pump, base, mapping = _datasets()
    for pct in (0, 100.01, -1, float('nan')):
        with pytest.raises(ValueError, match='percentile'):
            scan_drawdown_ranges(pump, base, mapping, percentile=pct)
