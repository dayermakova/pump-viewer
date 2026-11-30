"""Stage 2 UI: Observations tab, map markers, Plot time series, TOTIM marker, last request wins."""
import sys
from pathlib import Path
import numpy as np
import pytest
from pump_viewer.analysis import BaselineMapping
from pump_viewer.ui.main_window import MainWindow
from pump_viewer.ui.observation_panel import NO_POINTS
from pump_viewer.io.observations import read_pmwin_observation_file

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'io' / 'observations'))
from test_observations import write_obs, grid_and_datasets, ORIGIN  # noqa: E402


def _window(qtbot, with_points=True, tmp_path=None):
    grid, pump, base = grid_and_datasets()
    win = MainWindow(pump, base, BaselineMapping(steady_baseline_index=0))
    qtbot.addWidget(win)
    win.show()
    qtbot.waitUntil(lambda: win.bundle is not None and win._display_clim is not None, timeout=20000)
    if with_points:
        f = read_pmwin_observation_file(
            write_obs(tmp_path / 'syn.head_observation',
                      [('A', 1015., 4990., 0), ('B', 1040., 4970., 0), ('C', 1005., 4975., 1)]),
            'head', grid, ORIGIN)
        win.observation_files = [f]
        win.observation_panel.bind([f], grid.nlay)
        win.observation_panel.set_layer_filter(win.state.primary_layer)
        win._draw_observation_markers()
    return win


def _wait_series(qtbot, win):
    qtbot.waitUntil(lambda: win._series_pending is None and win.observation_panel.series is not None, timeout=20000)


def test_empty_project_shows_no_points_and_app_works(qtbot):
    win = _window(qtbot, with_points=False)
    assert win.observation_panel.info.text().startswith(NO_POINTS)
    assert win.observation_panel.plot.empty_text == NO_POINTS
    assert 'observations' not in win.map_plot.actors
    win.select_cell(0, 2, 3)
    win.plot_selected_cell()                    # cell time series still available
    _wait_series(qtbot, win)
    assert win.observation_panel.series.n_valid == 4
    win.close()


def test_point_selection_syncs_table_map_and_plot(qtbot, tmp_path):
    win = _window(qtbot, tmp_path=tmp_path)
    panel = win.observation_panel
    assert panel.table.rowCount() == 2           # layer filter = L1 by default; C is in L2
    assert 'observations' in win.map_plot.actors
    assert panel.plot.empty_text.startswith('Select a point')
    panel.select_point('head:B')
    assert win._obs_selected.name == 'B' and 'observation_selected' in win.map_plot.actors
    assert win.state.selected_cell == (0, 2, 2)
    _wait_series(qtbot, win)
    assert panel.series.layer == 0 and (panel.series.row, panel.series.column) == (2, 2)
    assert 'observed: none in source' in panel.plot.subtitle
    assert panel.metrics.text() == 'Metrics unavailable: no observed values'
    # map click near point A selects it in the table
    x, y = win._observation_world_xy(panel.point_by_id('head:A'))
    win._map_point_picked((x + 1.0, y - 1.0, 0.0))
    rows = panel.table.selectionModel().selectedRows()
    assert rows and panel.table.item(rows[0].row(), 0).text() == 'A'
    assert panel.point_box.currentData() == 'head:A'
    win.select_cell(1, 0, 0); win.plot_selected_cell()     # a cell plot clears the point selection
    assert not panel.table.selectionModel().selectedRows() and panel.current_point is None
    assert 'observation_selected' not in win.map_plot.actors
    win.close()


def test_markers_not_rebuilt_on_totim_and_marker_moves(qtbot, tmp_path):
    win = _window(qtbot, tmp_path=tmp_path)
    win.observation_panel.select_point('head:A')
    _wait_series(qtbot, win)
    plot = win.observation_panel.plot
    plot.grab()                                  # paint once
    builds, renders = win.observation_marker_builds, plot.static_renders
    for t in (1, 2, 3, 0):
        win.request_frame(t)
        qtbot.waitUntil(lambda: win.bundle.time_index == t, timeout=20000)
        assert plot.totim == win.bundle.totim
        plot.grab()
    assert win.observation_marker_builds == builds
    assert plot.static_renders == renders        # only the TOTIM marker was repainted
    win.layer_box.setCurrentIndex(1)             # layer change re-filters markers
    qtbot.waitUntil(lambda: win.state.primary_layer == 1, timeout=20000)
    assert win.observation_marker_builds > builds
    assert [win.observation_panel.table.item(r, 0).text() for r in range(win.observation_panel.table.rowCount())] == ['C']
    win.close()


def test_last_series_request_wins_and_cache(qtbot, tmp_path):
    win = _window(qtbot, tmp_path=tmp_path)
    win.mode_box.setCurrentIndex(1)              # drawdown
    qtbot.waitUntil(lambda: win.state.data_mode == 'drawdown', timeout=20000)
    for cell in [(0, 0, 0), (0, 0, 1), (1, 2, 3)]:
        win.select_cell(*cell); win.plot_selected_cell()
    _wait_series(qtbot, win)
    s = win.observation_panel.series
    assert (s.layer, s.row, s.column, s.mode) == (1, 2, 3, 'drawdown')
    np.testing.assert_allclose(s.values, 185. - (180. - 0.5 * np.arange(4)))
    n = len(win.series_timings)
    win.select_cell(1, 2, 3); win.plot_selected_cell()
    assert win.series_timings[-1][2] is True and len(win.series_timings) == n + 1   # cached, synchronous
    win.close()


def test_drawdown_without_baseline_falls_back_to_head(qtbot):
    grid, pump, _ = grid_and_datasets()
    win = MainWindow(pump, None, None)
    qtbot.addWidget(win); win.show()
    qtbot.waitUntil(lambda: win.bundle is not None, timeout=20000)
    win.select_cell(0, 0, 0); win.plot_selected_cell()
    _wait_series(qtbot, win)
    assert win.observation_panel.series.mode == 'head'
    win.close()


def test_panel_csv_and_png_export(qtbot, tmp_path):
    win = _window(qtbot, tmp_path=tmp_path)
    win.observation_panel.select_point('head:A')
    _wait_series(qtbot, win)
    csv_path = win.observation_panel.export_csv(str(tmp_path / 's.csv'))
    png_path = win.observation_panel.export_png(str(tmp_path / 's.png'))
    assert Path(csv_path).read_text().count('\n') == 2 + 1 + 4
    assert Path(png_path).stat().st_size > 5000
    win.close()
