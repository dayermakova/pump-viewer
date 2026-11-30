"""Stage 2: PMWIN observation files, cell time series, metrics, CSV and CLI."""
import os
import struct
from pathlib import Path
import numpy as np
import pytest
from pump_viewer.core import (ArrayHeadSource, BoundaryConditions, GridTransform,
    ModelDataset, ModelMetadata, StructuredGrid, TimeAxis, TimePoint, TimeUnit)
from pump_viewer.analysis import BaselineMapping
from pump_viewer.io.observations import (read_pmwin_observation_file, load_pmwin_observations,
                                         read_pmwin_grid_origin, ObservationFormatError)
from pump_viewer.analysis.timeseries import (cell_time_series, match_pairs, fit_metrics, write_series_csv,
                                             SeriesCache, TIME_MATCH_RTOL)

MM4 = os.environ.get('PMWIN_MM4_DIR')
BASE = os.environ.get('PUMP_VIEWER_BASELINE')


def write_obs(path, points, nlay=2):
    """Synthetic PMWIN7000 observation file (layout documented in io/observations/pmwin.py)."""
    out = bytearray(b'PMWIN7000_OBSERVATION_FILE')
    out += struct.pack('<i', len(points)) + bytes(62 - 30)
    for name, x, y, layer in points:
        rec = bytearray(1254)
        rec[:12] = name.ljust(12).encode()
        struct.pack_into('<h', rec, 12, -1)
        struct.pack_into('<2f', rec, 14, x, y)
        props = [0.0] * nlay
        props[layer] = 1.0
        struct.pack_into(f'<{nlay}f', rec, 22, *props)
        rec[1230:1233] = bytes((255, 0, 0))
        out += rec
    Path(path).write_bytes(bytes(out))
    return path


def grid_and_datasets():
    grid = StructuredGrid(2, 3, 4, np.array([10., 20., 15., 5.]), np.array([5., 10., 20.]),
        np.full((3, 4), 200.), np.stack([np.full((3, 4), 190.), np.full((3, 4), 170.)]))
    transform = GridTransform(grid)
    boundaries = BoundaryConditions(np.ones(grid.shape, dtype=int))
    boundaries.ibound[0, 1, 2] = 0
    axis = TimeAxis(tuple(TimePoint(0, i, float(i + 1), float(i + 1), i) for i in range(4)), TimeUnit.DAYS)
    values = np.full((4, *grid.shape), 180.)
    values -= np.arange(4).reshape(4, 1, 1, 1) * 0.5
    values[2, 0, 0, 0] = -1e30        # dry at step 3
    values[1, 0, 0, 0] = -999.99      # HNOFLO at step 2
    meta = ModelMetadata('test', 'synthetic', 'm', TimeUnit.DAYS, hdry=-1e30, hnoflo=-999.99)
    pump = ModelDataset(grid, transform, boundaries, ArrayHeadSource(values, axis), meta)
    steady = TimeAxis((TimePoint(0, 0, 0., 0., 0),), TimeUnit.DAYS)
    base = ModelDataset(grid, transform, boundaries, ArrayHeadSource(np.full((1, *grid.shape), 185.), steady), meta)
    return grid, pump, base


ORIGIN = (1000.0, 5000.0, 0.0)   # x_left, y_top, rotation


def test_coordinates_and_indices_are_converted_explicitly(tmp_path):
    grid, _, _ = grid_and_datasets()
    f = read_pmwin_observation_file(write_obs(tmp_path / 'm.head_observation', [('P1', 1015., 4990., 1)]),
                                    'head', grid, ORIGIN)
    p = f.points[0]
    assert (p.layer, p.row, p.column) == (1, 1, 1)           # 0-based; PMWIN rows from north
    assert (p.x, p.y) == pytest.approx((15.0, 25.0))           # local SW-origin metres
    assert GridTransform(grid).cell_center(1, 1) == pytest.approx((20.0, 25.0))
    assert p.metadata['world_xy'] == (1015.0, 4990.0) and p.name == 'P1' and p.id == 'head:P1'
    assert p.source.endswith('m.head_observation')
    assert not p.has_observed and p.observed.size == 0         # no invented measurements


def test_point_outside_grid_is_kept_but_not_located(tmp_path):
    grid, _, _ = grid_and_datasets()
    f = read_pmwin_observation_file(write_obs(tmp_path / 'm.head_observation',
                                              [('IN', 1001., 4999., 0), ('OUT', 1200., 4990., 0)]), 'head', grid, ORIGIN)
    assert [p.inside for p in f.points] == [True, False]
    assert any('outside' in w for w in f.warnings)


def test_subsidence_gets_no_layer(tmp_path):
    grid, _, _ = grid_and_datasets()
    f = read_pmwin_observation_file(write_obs(tmp_path / 'm.subsidence_observation', [('S', 1015., 4990., 1)]),
                                    'subsidence', grid, ORIGIN)
    assert f.points[0].layer is None and f.points[0].metadata['layer_proportions'] == [0.0, 1.0]


def test_empty_corrupt_and_missing_files(tmp_path):
    grid, _, _ = grid_and_datasets()
    (tmp_path / 'm.head_observation').write_bytes(b'')
    assert read_pmwin_observation_file(tmp_path / 'm.head_observation', 'head', grid, ORIGIN).status == 'empty'
    write_obs(tmp_path / 'z.conc_observation', [])
    assert read_pmwin_observation_file(tmp_path / 'z.conc_observation', 'concentration', grid, ORIGIN).status == 'empty'
    bad = tmp_path / 'b.compaction_observation'
    bad.write_bytes(b'NOT_PMWIN' + bytes(100))
    with pytest.raises(ObservationFormatError):
        read_pmwin_observation_file(bad, 'compaction', grid, ORIGIN)
    trunc = tmp_path / 't.subsidence_observation'
    trunc.write_bytes(write_obs(tmp_path / 'x', [('A', 1001., 4999., 0)]).read_bytes()[:-10])
    with pytest.raises(ObservationFormatError):
        read_pmwin_observation_file(trunc, 'subsidence', grid, ORIGIN)
    files = {f.kind: f for f in load_pmwin_observations(tmp_path, grid)}
    assert files['head'].status == 'empty' and files['compaction'].status == 'error'
    assert files['subsidence'].status == 'error' and files['drawdown'].status == 'missing'
    nothing = {f.kind: f.status for f in load_pmwin_observations(tmp_path / 'none', grid)}
    assert set(nothing.values()) == {'missing'}


def test_cell_series_head_drawdown_masks_and_baseline():
    _, pump, base = grid_and_datasets()
    s = cell_time_series(pump, 0, 0, 0, mode='head')
    assert list(s.status) == ['ok', 'missing', 'dry', 'ok']
    assert np.isnan(s.values[1]) and np.isnan(s.values[2])       # gaps, never 0
    np.testing.assert_array_equal(s.times, [1, 2, 3, 4])
    assert s.values[3] == 178.5
    d = cell_time_series(pump, 1, 2, 3, mode='drawdown', baseline=base, mapping=BaselineMapping(steady_baseline_index=0))
    np.testing.assert_allclose(d.values, 185. - (180. - 0.5 * np.arange(4)))
    inactive = cell_time_series(pump, 0, 1, 2)
    assert set(inactive.status) == {'inactive'} and inactive.n_valid == 0
    with pytest.raises(ValueError, match='baseline'):
        cell_time_series(pump, 0, 0, 0, mode='drawdown')          # Head stays available without baseline
    with pytest.raises(IndexError):
        cell_time_series(pump, 0, 3, 0)
    assert cell_time_series(pump, 0, 0, 0, cancelled=lambda: True) is None


def test_series_reads_one_layer_per_step_not_the_4d_array():
    _, pump, _ = grid_and_datasets()
    calls = []
    orig = pump.heads.read_layer
    pump.heads.read_layer = lambda i, k: calls.append((i, k)) or orig(i, k)
    pump.heads.read_frame = lambda i: pytest.fail('full frame read for a cell series')
    cell_time_series(pump, 1, 0, 0)
    assert calls == [(i, 1) for i in range(4)]


def test_time_matching_and_metrics():
    sim_t = np.array([1., 2., 3., 4.]); sim_v = np.array([1., 2., np.nan, 4.])
    # 2.5 is not a stored time: never matched to the nearest day; 3 hits a gap; 5 is outside
    pairs = match_pairs(sim_t, sim_v, [1., 2.5, 3., 4. * (1 + TIME_MATCH_RTOL / 2), 5.], [1.5, 9., 9., 3., 9.])
    assert [p[0] for p in pairs] == pytest.approx([1., 4.])
    m = fit_metrics(pairs)
    # differences sim-obs: -0.5, +1.0
    assert m['n'] == 2 and m['bias'] == pytest.approx(0.25)
    assert m['mae'] == pytest.approx(0.75) and m['rmse'] == pytest.approx(np.sqrt((0.25 + 1.0) / 2))
    assert fit_metrics([]) == {'rmse': None, 'mae': None, 'bias': None, 'n': 0}


def test_series_csv_keeps_gaps_empty(tmp_path):
    _, pump, _ = grid_and_datasets()
    s = cell_time_series(pump, 0, 0, 0)
    path = write_series_csv(tmp_path / 's.csv', s)
    rows = [r for r in Path(path).read_text().splitlines() if not r.startswith('#')]
    assert rows[0] == 'totim,head_m,status,observed_m'
    assert rows[2] == '2,,missing,' and rows[3] == '3,,dry,'


def test_series_cache_key_separates_mode_and_baseline():
    _, pump, base = grid_and_datasets()
    c = SeriesCache(size=2)
    k1 = c.key(pump, 0, 0, 0, 'head', base); k2 = c.key(pump, 0, 0, 0, 'drawdown', base)
    k3 = c.key(pump, 0, 0, 0, 'drawdown', object())
    assert len({k1, k2, k3}) == 3 and c.key(pump, 0, 0, 0, 'head', None) == k1
    c.put(k1, 1); c.put(k2, 2); c.put(k3, 3)
    assert c.get(k1) is None and c.get(k3) == 3


@pytest.mark.skipif(not MM4, reason='PMWIN_MM4_DIR not set')
def test_real_mm4_observation_files():
    from pump_viewer.ui.model import open_scenario
    pump, base, mapping = open_scenario(MM4, None)
    try:
        files = {f.kind: f for f in load_pmwin_observations(MM4, pump.grid)}
        assert files['drawdown'].status == 'missing'
        for kind in ('head', 'concentration', 'compaction', 'subsidence'):
            f = files[kind]
            assert f.status == 'ok' and f.size_bytes == 225782 and f.n_points == 180
            assert f.n_observed_values == 0 and f.metadata['undecoded_value_records'] == 0
        head = files['head'].points
        assert sum(p.layer == 0 for p in head) == 143 and sum(p.layer == 2 for p in head) == 37
        assert all(p.inside for p in head)
        assert all(pump.boundaries.ibound[p.layer, p.row, p.column] != 0 for p in head)
        p1 = head[0]
        assert p1.name == '1' and p1.metadata['world_xy'] == (8078.0, 14880.0)
        assert (p1.layer, p1.row, p1.column) == (0, 70, 117)
        assert read_pmwin_grid_origin(Path(MM4) / 'mm4.grd') == (6899.0, 15583.0, 0.0)
    finally:
        pump.close()


@pytest.mark.skipif(not (MM4 and BASE), reason='mm4 / baseline not set')
def test_real_mm4_cell_series_matches_frames():
    from pump_viewer.ui.model import open_scenario
    pump, base, mapping = open_scenario(MM4, BASE)
    try:
        s = cell_time_series(pump, 0, 70, 117, mode='drawdown', baseline=base, mapping=mapping)
        assert len(s.times) == 180 and s.n_valid == 180
        b = float(base.heads.read_frame(0)[0, 70, 117])
        for day in (1, 90, 180):
            h = float(pump.heads.read_frame(day - 1)[0, 70, 117])
            assert s.times[day - 1] == day and s.values[day - 1] == b - h
    finally:
        pump.close(); base.close()


@pytest.mark.skipif(not MM4, reason='PMWIN_MM4_DIR not set')
def test_cli_headless_exports(tmp_path, capsys):
    from pump_viewer.cli import main
    rc = main(['--pmwin', MM4, '--list-observations', '--export-observations', str(tmp_path / 'p.csv'),
               '--cell', '3', '107', '101', '--export-timeseries', str(tmp_path / 't.csv'),
               '--export-timeseries-png', str(tmp_path / 't.png'), '--totim', '90'])
    assert rc == 0
    out = capsys.readouterr().out
    assert 'head          ok       points= 180 observed=   0' in out and 'drawdown      missing' in out
    assert len((tmp_path / 'p.csv').read_text().splitlines()) == 2 + 720
    rows = [r for r in (tmp_path / 't.csv').read_text().splitlines() if not r.startswith('#')]
    assert len(rows) == 181 and rows[0].startswith('totim,head_m')
    assert (tmp_path / 't.png').stat().st_size > 10000
    assert main(['--pmwin', MM4, '--observation-id', 'head:nope', '--export-timeseries', str(tmp_path / 'x.csv')]) == 2
