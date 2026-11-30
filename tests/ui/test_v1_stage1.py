"""V1 stage 1: status bar after scale scans, contour label thinning, VE subtitle."""
import numpy as np
import pytest
from pump_viewer.analysis import BaselineMapping
from pump_viewer.ui.main_window import MainWindow
from pump_viewer.ui.contours import (thin_contour_labels, contour_label_candidates,
                                     label_min_distance, screen_label_distance)

from pump_viewer.core import (ArrayHeadSource, BoundaryConditions, GridTransform,
    ModelDataset, ModelMetadata, StructuredGrid, TimeAxis, TimePoint, TimeUnit)


@pytest.fixture
def datasets():
    """Same small synthetic pumping/baseline pair as tests/ui/test_gate2.py."""
    grid = StructuredGrid(2, 3, 4, np.array([10., 20., 15., 5.]), np.array([5., 10., 20.]),
        np.full((3, 4), 200.), np.stack([np.full((3, 4), 190.), np.full((3, 4), 170.)]))
    transform = GridTransform(grid)
    boundaries = BoundaryConditions(np.ones(grid.shape, dtype=int))
    boundaries.ibound[0, 1, 2] = 0
    axis = TimeAxis((TimePoint(0, 0, 1., 1., 0), TimePoint(1, 0, 4., 4., 1)), TimeUnit.DAYS)
    values = np.ones((2, *grid.shape)) * np.arange(2).reshape(2, 1, 1, 1)
    values += 180
    values[0, 0, 1, 1] = 179.0
    values[1, 1, 2, 3] = 170.0
    values[1, 0, 0, 0] = -1e30
    metadata = ModelMetadata('test', 'synthetic', 'm', TimeUnit.DAYS, hdry=-1e30, hnoflo=-999.99)
    pump = ModelDataset(grid, transform, boundaries, ArrayHeadSource(values, axis), metadata)
    steady = TimeAxis((TimePoint(0, 0, 0., 0., 0),), TimeUnit.DAYS)
    base = ModelDataset(grid, transform, boundaries, ArrayHeadSource(np.ones((1, *grid.shape)) * 185, steady), metadata)
    return pump, base


# (a) status bar ---------------------------------------------------------

def test_status_bar_leaves_computing_message_after_scale_ready(qtbot, datasets):
    pump, base = datasets
    win = MainWindow(pump, base, BaselineMapping(steady_baseline_index=0))
    qtbot.addWidget(win)
    win.show()
    qtbot.waitUntil(lambda: win.bundle is not None and win._head_ranges is not None, timeout=20000)
    win.mode_box.setCurrentIndex(1)  # Drawdown
    qtbot.waitUntil(lambda: win.state.data_mode == 'drawdown' and win.state.drawdown_range is not None
                    and win._display_clim is not None, timeout=20000)
    qtbot.waitUntil(lambda: not win.statusBar().currentMessage().startswith('Computing'), timeout=20000)
    msg = win.statusBar().currentMessage()
    assert msg.startswith('Ready')
    assert 'Δh' in msg
    win.close()


def test_status_ready_replaces_stale_computing_notice(qtbot, datasets):
    pump, base = datasets
    win = MainWindow(pump, base, BaselineMapping(steady_baseline_index=0))
    qtbot.addWidget(win)
    win.show()
    qtbot.waitUntil(lambda: win.bundle is not None and win._display_clim is not None, timeout=20000)
    win.statusBar().showMessage('Computing fixed Δh layer scale')
    win._render_bundle(win.bundle)
    assert win.statusBar().currentMessage().startswith('Ready')
    # Other messages (errors etc.) are not overwritten by a re-render.
    win.statusBar().showMessage('Error | Δh scale scan failed: boom')
    win._render_bundle(win.bundle)
    assert win.statusBar().currentMessage() == 'Error | Δh scale scan failed: boom'
    win.close()


class _FakeTask:
    def __init__(self, token):
        self.token = token


def _ready_window(qtbot, datasets):
    pump, base = datasets
    win = MainWindow(pump, base, BaselineMapping(steady_baseline_index=0))
    qtbot.addWidget(win)
    win.show()
    qtbot.waitUntil(lambda: win.bundle is not None and win._display_clim is not None
                    and not win._scale_pending and not win._head_scale_pending, timeout=20000)
    return win


def test_stale_scale_task_does_not_overwrite_current_status(qtbot, datasets):
    win = _ready_window(qtbot, datasets)
    g = win.state.generation
    current = (g, 'scale', win.state.drawdown_percentile)
    win._scale_task, win._scale_pending = _FakeTask(current), True
    win.statusBar().showMessage('Computing fixed Δh layer scale')
    old = (g - 1, 'scale', win.state.drawdown_percentile)
    win._scale_ready((old, object()))            # stale result
    win._scale_error(old, 'RuntimeError: stale')  # stale error
    assert win._scale_pending and win._scale_task.token == current
    assert win.statusBar().currentMessage() == 'Computing fixed Δh layer scale'
    win._scale_error(current, 'RuntimeError: boom')  # the current task fails
    assert not win._scale_pending and win._scale_task is None
    assert win.statusBar().currentMessage() == 'Error | Δh scale scan failed: RuntimeError: boom'
    win.close()


def test_head_scale_task_ends_ready_error_or_cancelled(qtbot, datasets):
    win = _ready_window(qtbot, datasets)
    g = win.state.generation
    # superseded generation -> Cancelled (only while something waited on it)
    tok = (g - 1, 'head_scale')
    win._head_task, win._head_scale_pending = _FakeTask(tok), True
    win.statusBar().showMessage('Computing fixed L1 head scale')
    win._head_scale_ready((tok, None))
    assert win.statusBar().currentMessage().startswith('Cancelled')
    assert not win._head_scale_pending
    # error of the current task -> Error
    tok = (g, 'head_scale')
    win._head_task, win._head_scale_pending = _FakeTask(tok), True
    win._head_scale_error(tok, 'OSError: x')
    assert win.statusBar().currentMessage().startswith('Error | ')
    # success of the current task -> Ready
    ranges = win._head_ranges
    win._head_task, win._head_scale_pending = _FakeTask(tok), True
    win.statusBar().showMessage('Computing fixed L1 head scale')
    win._head_scale_ready((tok, ranges))
    assert win.statusBar().currentMessage().startswith('Ready')
    win.close()


# (b) contour label thinning -------------------------------------------

def _rings(centre, radii, n=64):
    out = []
    for r in radii:
        t = np.linspace(0, 2 * np.pi, n + 1)
        pts = np.column_stack((centre[0] + r * np.cos(t), centre[1] + r * np.sin(t)))
        out.append(np.stack((pts[:-1], pts[1:]), axis=1))
    return out


def test_crowded_cone_labels_keep_minimum_spacing():
    radii = [400, 300, 220, 160, 120, 90, 70, 55, 45, 38]   # lines crowd towards the centre
    levels = [0.5 * (i + 1) for i in range(len(radii))]
    segs = _rings((1000., 1000.), radii)
    cands = [contour_label_candidates(s) for s in segs]
    xy, labels = thin_contour_labels(levels, cands, step=0.5, min_distance=100.)
    assert 0 < len(labels) < len(levels)            # some inner lines unlabelled
    d = np.linalg.norm(xy[:, None] - xy[None], axis=2) + np.eye(len(xy)) * 1e9
    assert d.min() >= 100. - 1e-9
    assert labels == sorted(labels, key=float)       # ascending order is kept
    # Rounder levels (integers here) are labelled before half-steps.
    assert {'1', '2', '3'} & set(labels)


def test_uncrowded_labels_all_kept_at_longest_segment():
    segs = [np.array([[[0., 0.], [10., 0.]], [[0., 100.], [1., 100.]]]),
            np.array([[[0., 500.], [10., 500.]]])]
    xy, labels = thin_contour_labels([1.0, 2.0], [contour_label_candidates(s) for s in segs],
                                     step=1.0, min_distance=50.)
    assert labels == ['1', '2']
    np.testing.assert_allclose(xy, [[5., 0.], [5., 500.]])


def test_candidates_spread_around_ring_and_default_spacing(datasets):
    seg = _rings((0., 0.), [100.])[0]
    cand = contour_label_candidates(seg, n_bins=8)
    assert len(cand) == 8
    angles = np.sort(np.arctan2(cand[:, 1], cand[:, 0]))
    assert np.ptp(angles) > np.pi
    pump, _ = datasets
    assert label_min_distance(pump) == pytest.approx(0.08 * 35.)  # min(50, 35) model side
    assert label_min_distance(None) == 0.0


def test_window_map_labels_thinned(qtbot, datasets):
    pump, base = datasets
    win = MainWindow(pump, base, BaselineMapping(steady_baseline_index=0))
    qtbot.addWidget(win)
    win.show()
    qtbot.waitUntil(lambda: win.bundle is not None and win._display_clim is not None, timeout=20000)
    win.contour_step.setValue(0.05)   # very dense lines on the tiny synthetic grid
    labels = list(win._contour_label_texts)
    assert labels
    assert len(labels) == len(set(labels))
    win.close()


def _min_pair_distance(xy):
    if len(xy) < 2:
        return np.inf
    d = np.linalg.norm(xy[:, None] - xy[None], axis=2) + np.eye(len(xy)) * 1e18
    return d.min()


def test_labels_keep_screen_spacing_and_follow_zoom(qtbot, datasets):
    win = _ready_window(qtbot, datasets)
    win.contour_step.setValue(0.05)
    d0 = win._contour_label_min_distance
    assert d0 == pytest.approx(screen_label_distance(win.map_plot))
    assert _min_pair_distance(win._contour_label_coords) >= d0 - 1e-9
    cam = win.map_plot.camera
    cam.SetParallelScale(cam.GetParallelScale() / 4.)   # zoom in x4
    qtbot.waitUntil(lambda: win._contour_label_min_distance < d0 / 3., timeout=5000)
    d1 = win._contour_label_min_distance
    assert d1 == pytest.approx(d0 / 4., rel=1e-3)
    assert _min_pair_distance(win._contour_label_coords) >= d1 - 1e-9
    assert len(win._contour_label_texts) == len(set(win._contour_label_texts))
    win.close()


def test_repeated_switching_does_not_accumulate_actors(qtbot, datasets):
    win = _ready_window(qtbot, datasets)
    pump, base = datasets
    frame0 = np.array(pump.heads.read_frame(0), copy=True)

    def cycle():
        for mode in (1, 0, 1):
            win.mode_box.setCurrentIndex(mode)
            qtbot.waitUntil(lambda: win._display_clim is not None and not win._scale_pending, timeout=20000)
        for t in (1, 0):
            win.request_frame(t)
            qtbot.waitUntil(lambda: win.bundle is not None and win.bundle.time_index == t, timeout=20000)
        for k in (1, 0):
            win.layer_box.setCurrentIndex(k)
            qtbot.waitUntil(lambda: win.state.primary_layer == k and win._display_clim is not None, timeout=20000)
        win.ve_spin.setValue(10.); win.ve_spin.setValue(20.)
        win.contour_step.setValue(0.1); win.contour_step.setValue(0.05)
        qtbot.wait(50)

    cycle()
    n_map = len(win.map_plot.renderer.actors)
    n_block = len(win.block_plot.renderer.actors)
    n_map_props = win.map_plot.renderer.GetViewProps().GetNumberOfItems()
    for _ in range(4):
        cycle()
    assert len(win.map_plot.renderer.actors) == n_map
    assert len(win.block_plot.renderer.actors) == n_block
    assert win.map_plot.renderer.GetViewProps().GetNumberOfItems() == n_map_props
    # Source arrays are untouched by rendering and labelling.
    np.testing.assert_array_equal(pump.heads.read_frame(0), frame0)
    win.close()


def test_drawdown_values_and_masks_are_exact(qtbot, datasets):
    win = _ready_window(qtbot, datasets)
    pump, base = datasets
    win.mode_box.setCurrentIndex(1)
    win.request_frame(1)
    qtbot.waitUntil(lambda: win.bundle is not None and win.bundle.time_index == 1
                    and win.bundle.drawdown is not None, timeout=20000)
    heads = np.asarray(pump.heads.read_frame(1), dtype=float)
    dd = win.bundle.drawdown
    mask = np.ma.getmaskarray(dd)
    assert mask[0, 0, 0]          # dry cell (HDRY) masked, not drawn as a huge value
    assert mask[0, 1, 2]          # IBOUND = 0 masked
    ok = ~mask
    np.testing.assert_array_equal(np.ma.getdata(dd)[ok], (185. - heads)[ok])  # no smoothing
    win.close()


# (c) VE in subtitles ----------------------------------------------------

def test_ve_change_updates_block_subtitle_and_not_map(qtbot, datasets):
    win = _ready_window(qtbot, datasets)
    assert 'VE' not in win.map_subtitle.text()        # 2D map: VE has no meaning
    assert 'VE ×20' in win.block_subtitle.text()
    for ve in (1., 10., 40.):
        win.ve_spin.setValue(ve)
        assert win.state.ve == ve
        assert f'VE ×{ve:g} ' in win.block_subtitle.text() + ' '
        assert 'VE' not in win.map_subtitle.text()
    # block geometry follows the VE value
    low = float(np.min(win.pump.grid.botm))
    mesh = win.block_meshes[0]
    z = np.asarray(mesh.points[:, 2]); orig = np.asarray(mesh.field_data['original_z'])
    np.testing.assert_allclose(z, low + (orig - low) * 40.)
    win.close()
