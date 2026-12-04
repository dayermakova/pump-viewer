"""Synthetic offscreen integration for persistent geometry, masks and picking."""
from dataclasses import replace
import numpy as np
import pytest
from pump_viewer.core import (ArrayHeadSource, BoundaryConditions, GridTransform,
    ModelDataset, ModelMetadata, StructuredGrid, TimeAxis, TimePoint, TimeUnit)
from pump_viewer.analysis import BaselineMapping
from pump_viewer.ui.geometry import map_cells, map_grid, block_layer, set_values, pick_map, decode_cell_id
from pump_viewer.ui.main_window import MainWindow
from pump_viewer.ui.drawdown_scale import scan_drawdown_ranges, choose_drawdown_range


@pytest.fixture
def datasets():
    grid = StructuredGrid(2, 3, 4, np.array([10., 20., 15., 5.]), np.array([5., 10., 20.]),
        np.full((3, 4), 200.), np.stack([np.full((3, 4), 190.), np.full((3, 4), 170.)]))
    transform = GridTransform(grid)
    boundaries = BoundaryConditions(np.ones(grid.shape, dtype=int))
    boundaries.ibound[0, 1, 2] = 0
    axis = TimeAxis((TimePoint(0, 0, 1., 1., 0), TimePoint(1, 0, 4., 4., 1)), TimeUnit.DAYS)
    values = np.ones((2, *grid.shape)) * np.arange(2).reshape(2, 1, 1, 1)
    values += 180
    values[0, 0, 1, 1] = 179.0  # layer 1 local drawdown 6 at t0
    values[1, 1, 2, 3] = 170.0  # layer 2 local drawdown 15 at t1
    values[1, 0, 0, 0] = -1e30  # dry at displayed frame for selection test
    metadata = ModelMetadata('test', 'synthetic', 'm', TimeUnit.DAYS, hdry=-1e30, hnoflo=-999.99)
    pump = ModelDataset(grid, transform, boundaries, ArrayHeadSource(values, axis), metadata)
    steady = TimeAxis((TimePoint(0, 0, 0., 0., 0),), TimeUnit.DAYS)
    base = ModelDataset(grid, transform, boundaries, ArrayHeadSource(np.ones((1, *grid.shape)) * 185, steady), metadata)
    return pump, base


def test_map_order_and_pick(datasets):
    pump, _ = datasets
    m = map_grid(pump)
    assert m.n_cells == 12
    assert np.array_equal(m.cell_data['source_cell_id'][:4], [8, 9, 10, 11])
    assert map_cells(np.arange(12).reshape(3, 4)).tolist() == list(range(8, 12)) + list(range(4, 8)) + list(range(4))
    assert pick_map(pump, 15, 7, 1) == (1, 2, 1)
    assert pick_map(pump, -1, 7, 1) is None


def test_block_source_ids_and_scalar_updates(datasets):
    pump, _ = datasets
    mesh = block_layer(pump, 1, 1., False)
    assert mesh.n_cells > 0
    assert set(np.unique(mesh.cell_data['source_cell_id'])).issubset(set(range(12, 24)))
    before = mesh.n_points
    good = np.ones(pump.grid.shape, dtype=bool)
    field = np.arange(24).reshape(pump.grid.shape)
    set_values(mesh, field, good)
    assert mesh.n_points == before
    assert np.array_equal(np.asarray(mesh.cell_data['value']), field.ravel()[mesh.cell_data['source_cell_id']])
    assert decode_cell_id(23, pump.grid) == (1, 2, 3)


def test_window_time_and_fixed_scale(qtbot, datasets, tmp_path):
    pump, base = datasets
    win = MainWindow(pump, base, BaselineMapping(steady_baseline_index=0))
    qtbot.addWidget(win)
    win.show()
    qtbot.waitUntil(lambda: win.bundle is not None and win.state.drawdown_range is not None, timeout=20000)
    ids = [id(win.map_mesh), *[id(mesh) for mesh in win.block_meshes]]
    fixed = win.state.drawdown_range
    win.slider.setValue(1)
    qtbot.waitUntil(lambda: win.bundle is not None and win.bundle.time_index == 1, timeout=20000)
    assert win.bundle.totim == 4
    assert win.state.displayed_time_index == 1
    assert [id(win.map_mesh), *[id(mesh) for mesh in win.block_meshes]] == ids
    assert win.state.drawdown_range == fixed
    win.select_cell(0, 0, 0)
    assert 'masked' in win.selection_label.text() or 'dry' in win.selection_label.text()
    win.ve_spin.setValue(2.)
    assert win.state.ve == 2
    out = win.export_png(tmp_path / 'map.png', 'map', size=(640, 480))
    assert out.is_file() and out.with_suffix('.png.json').is_file()
    win.close()


def test_stale_frame_ignored(qtbot, datasets):
    pump, _ = datasets
    win = MainWindow(pump)
    qtbot.addWidget(win)
    win.show()
    win.request_frame(1)
    win.request_frame(0)
    qtbot.waitUntil(lambda: win.bundle is not None and win.state.displayed_time_index == 0, timeout=20000)
    assert win.bundle.totim == 1
    win.close()


def test_head_scale_is_per_layer_and_time_fixed(datasets):
    from pump_viewer.ui.head_scale import scan_head_ranges
    pump, _ = datasets
    ranges = scan_head_ranges(pump)
    assert len(ranges) == pump.grid.nlay
    assert ranges[0] is not None and ranges[1] is not None
    assert ranges[0][0] > -1e20  # HDRY cannot contaminate the limits


@pytest.mark.parametrize('percentile', [100.0, 99.5])
def test_drawdown_scale_scan_ranges(datasets, percentile):
    pump, base = datasets
    ranges = scan_drawdown_ranges(pump, base, BaselineMapping(steady_baseline_index=0), percentile=percentile)
    assert ranges.global_range is not None
    assert ranges.exact_global_range is not None
    assert ranges.exact_global_range[0] <= ranges.global_range[0]
    assert ranges.exact_global_range[1] >= ranges.global_range[1]
    assert len(ranges.layer_ranges) == pump.grid.nlay
    assert len(ranges.exact_layer_ranges) == pump.grid.nlay
    assert choose_drawdown_range(ranges, mode='layer', layer_index=0) is not None
    assert choose_drawdown_range(ranges, mode='manual', layer_index=0, manual=(7, 3)) == (3.0, 7.0)


def test_window_drawdown_scale_modes(qtbot, datasets):
    pump, base = datasets
    win = MainWindow(pump, base, BaselineMapping(steady_baseline_index=0))
    qtbot.addWidget(win)
    win.show()
    win.mode_box.setCurrentIndex(win.mode_box.findData('drawdown'))
    qtbot.waitUntil(lambda: win.bundle is not None and win.state.drawdown_range is not None, timeout=20000)
    win.layer_box.setCurrentIndex(0)
    qtbot.waitUntil(lambda: win.state.drawdown_range is not None, timeout=20000)
    layer0 = win.state.drawdown_range
    win.scale_box.setCurrentIndex(win.scale_box.findData('global'))
    qtbot.waitUntil(lambda: win.state.drawdown_range is not None and win.state.drawdown_range != layer0, timeout=20000)
    global_range = win.state.drawdown_range
    assert global_range[1] >= layer0[1]
    win.scale_box.setCurrentIndex(win.scale_box.findData('manual'))
    win.vmin_spin.setValue(1.25)
    win.vmax_spin.setValue(2.5)
    qtbot.waitUntil(lambda: win.state.drawdown_range == (1.25, 2.5), timeout=20000)
    win.close()


def test_picking_absent_interactor_does_not_crash(qtbot, datasets, monkeypatch):
    pump, _ = datasets
    win = MainWindow(pump)
    qtbot.addWidget(win)
    assert isinstance(win._map_picking_enabled, bool)
    assert isinstance(win._block_picking_enabled, bool)
    win.close()


def test_k_all_layers_default_and_scope(qtbot, datasets):
    pump, _ = datasets
    pump.grid.botm[:] = [np.full((3,4),199.), np.full((3,4),198.)]
    win = MainWindow(pump)
    qtbot.addWidget(win)
    try:
        assert win.windowTitle() == 'Pump Viewer 0.10.0 beta'
        assert win.state.all_layers and win.state.ve == 20.0
        assert win.block_color_scope.currentData() == 'map'
        assert len(win.block_meshes) == 2
        assert sum(m.n_cells for m in win.block_meshes) == 19
        identifiers = np.concatenate([m.cell_data['source_cell_id'] for m in win.block_meshes])
        assert len(set(identifiers)) == 19
        assert {decode_cell_id(i,pump.grid)[0] for i in identifiers} == {0,1}
        assert all(a.GetVisibility() for a in win.block_actors)
        win.block_scope.setCurrentIndex(1)
        assert [bool(a.GetVisibility()) for a in win.block_actors] == [True,False]
        win.layer_box.setCurrentIndex(1)
        assert [bool(a.GetVisibility()) for a in win.block_actors] == [False,True]
        win.block_scope.setCurrentIndex(0)
        assert all(a.GetVisibility() for a in win.block_actors)
        assert np.array_equal(identifiers, np.concatenate([m.cell_data['source_cell_id'] for m in win.block_meshes]))
    finally:
        win.close()


def test_k_slider_last_request_wins(qtbot, datasets, monkeypatch):
    import threading
    import pump_viewer.ui.coordinator as coordinator
    from PySide6.QtCore import QThread
    pump, _ = datasets
    win = MainWindow(pump)
    qtbot.addWidget(win)
    started, release = threading.Event(), threading.Event()
    original = coordinator.compute_bundle
    def delayed(p, b, m, index, gen, req):
        if index == 1:
            started.set()
            assert release.wait(10)
        return original(p,b,m,index,gen,req)
    try:
        qtbot.waitUntil(lambda: win.bundle is not None, timeout=20000)
        monkeypatch.setattr(coordinator, 'compute_bundle', delayed)
        committed = []
        win.coordinator.frame_ready.connect(lambda b: committed.append((b.time_index,QThread.currentThread())))
        win.slider.setValue(1)
        qtbot.waitUntil(started.is_set, timeout=20000)
        win.slider.setValue(0)
        release.set()
        qtbot.waitUntil(lambda: bool(committed), timeout=20000)
        qtbot.waitUntil(lambda: not win.coordinator.active, timeout=20000)
        assert all(index == 0 and thread == win.thread() for index,thread in committed)
        assert win.slider.value() == win.state.displayed_time_index == win.state.requested_time_index == 0
    finally:
        release.set()
        win.close()


def test_k_round3_interactive_cli_initial_state(qtbot, datasets, monkeypatch, tmp_path):
    from PySide6.QtWidgets import QApplication
    from pump_viewer.cli import main
    from pump_viewer.ui import main_window, model
    from pump_viewer.ui.coordinator import FrameCoordinator
    pump, base = datasets
    mapping = BaselineMapping(steady_baseline_index=0)
    windows, requests = [], []
    original_request = FrameCoordinator.request

    def record_request(self, index):
        requests.append(index)
        return original_request(self, index)

    def create_window(*args, **kwargs):
        win = MainWindow(*args, **kwargs)
        windows.append(win)
        qtbot.addWidget(win)
        return win

    monkeypatch.setattr(FrameCoordinator, 'request', record_request)
    monkeypatch.setattr(model, 'open_scenario', lambda *args: (pump, base, mapping))
    for name in ('discret.dat','bas.dat','heads.dat'):
        (tmp_path/name).touch()  # the mocked loader supplies the actual dataset
    monkeypatch.setattr(main_window, 'MainWindow', create_window)
    # Keep the CLI's real construction/binding path, but let qtbot own the loop.
    monkeypatch.setattr(QApplication, 'exec', staticmethod(lambda: 0))
    try:
        assert main(['--pmwin', str(tmp_path), '--baseline', 'fixture.npz',
                     '--mode', 'drawdown', '--layer', '2', '--totim', '4']) == 0
        win = windows[0]
        assert win.state.data_mode == win.mode_box.currentData() == 'drawdown'
        assert win.state.primary_layer == win.layer_box.currentIndex() == 1
        assert win.slider.value() == win.state.requested_time_index == 1
        assert win.contour_step.value() == .5
        qtbot.waitUntil(lambda: win.bundle is not None and win._display_clim is not None,
                        timeout=20000)
        assert requests == [1]
        assert win.bundle.totim == 4 and win.state.displayed_time_index == 1
        win._show_work_panel(win.section_dock)
        assert win.section_panel.canvas.profile is not None
        assert win.section_panel.canvas.profile.totim == 4
        assert 'L2' in win.map_title.text()
        assert 'TOTIM 4' in win.map_subtitle.text()
    finally:
        for win in windows:
            win.close()


def test_k_round3_live_titles_docks_and_contour_toggle(qtbot, datasets, monkeypatch):
    from PySide6.QtWidgets import QDockWidget, QToolBar
    from pump_viewer.ui import main_window
    pump, base = datasets
    win = MainWindow(pump, base, BaselineMapping(steady_baseline_index=0))
    qtbot.addWidget(win)
    win.show()
    try:
        qtbot.waitUntil(lambda: win.bundle is not None and win._display_clim is not None,
                        timeout=20000)
        for width, height in ((1500,900), (1100,700), (1500,900)):
            win.resize(width,height)
            qtbot.wait(30)
            for plot, title, subtitle, prefix in (
                    (win.map_plot, win.map_title, win.map_subtitle, 'map'),
                    (win.block_plot, win.block_title, win.block_subtitle, 'block')):
                assert title.isVisible() and subtitle.isVisible()
                assert title.parent() == subtitle.parent() == plot.parent()
                assert title.geometry().bottom() < subtitle.geometry().top()
                assert subtitle.geometry().bottom() < plot.geometry().top()
                assert f'{prefix}_banner' not in plot.actors
                assert f'{prefix}_detail' not in plot.actors
        win.request_frame(1)
        qtbot.waitUntil(lambda: 'TOTIM 4' in win.map_subtitle.text(), timeout=20000)
        assert 'TOTIM 4' in win.block_subtitle.text()
        assert 'TOTIM 1' not in win.map_subtitle.text()
        toolbar_actions = [a for bar in win.findChildren(QToolBar) for a in bar.actions()]
        # V1 stage 2 adds the Observations tab, V1 stage 7 the Animation tab: five tabbed bottom docks.
        for dock in (win.section_dock, win.budget_dock, win.particle_dock, win.observation_dock, win.animation_dock):
            assert dock.toggleViewAction() not in toolbar_actions
            assert not dock.features() & QDockWidget.DockWidgetFeature.DockWidgetClosable
            assert len(win.tabifiedDockWidgets(dock)) == 4
        # One known interior contour avoids depending on tiny fixture edge clipping.
        monkeypatch.setattr(main_window, 'contour_segments', lambda *args: iter([
            (180.5, np.array([[[15., 15.], [25., 20.]]]))]))
        win._draw_contours(win.bundle)
        def has_labels():
            return any(name in win.map_plot.actors
                       for name in ('contour_labels', 'contour_labels-labels'))
        assert 'contours' in win.map_plot.actors and has_labels()
        win.map_contour_labels.setChecked(False)
        assert 'contours' in win.map_plot.actors and not has_labels()
        win.map_contour_labels.setChecked(True)
        assert has_labels()
    finally:
        win.close()
