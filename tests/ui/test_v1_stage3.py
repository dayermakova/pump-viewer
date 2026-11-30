"""V1 stage 3: time playback (controller, background reads, window sync)."""
import time
import numpy as np
import pytest
from PySide6.QtCore import QObject, Signal

from pump_viewer.analysis import BaselineMapping
from pump_viewer.core import (ArrayHeadSource, BoundaryConditions, GridTransform,
    ModelDataset, ModelMetadata, StructuredGrid, TimeAxis, TimePoint, TimeUnit)
from pump_viewer.ui.coordinator import FrameCoordinator, bundle_nbytes
from pump_viewer.ui.main_window import MainWindow
from pump_viewer.ui.playback_controller import (PlaybackController, SPEEDS, PLAYING,
    PAUSED, STOPPED, BUFFERING)

TOTIMS = (1., 2., 4., 7., 15., 30.)          # deliberately non-uniform


class FakeTimer(QObject):
    timeout = Signal()
    def __init__(self):
        super().__init__()
        self.interval, self.running = None, False
    def setInterval(self, ms): self.interval = ms
    def start(self): self.running = True
    def stop(self): self.running = False
    def isActive(self): return self.running
    def fire(self): self.timeout.emit()


class FakeClock:
    def __init__(self): self.t = 0.0
    def __call__(self): return self.t


def make_ctrl(n=6, position=0):
    timer, clock = FakeTimer(), FakeClock()
    c = PlaybackController(timer=timer, clock=clock)
    c.bind(n, position)
    requests = []
    c.request_index.connect(requests.append)
    return c, timer, clock, requests


def advance(c, timer, clock, requests, dt=None):
    """One timer tick, then the 'window' displays whatever was requested."""
    clock.t += dt if dt is not None else 1.0 / c.speed
    timer.fire()
    if c._waiting is not None:
        c.frame_displayed(requests[-1])


def _datasets(nsteps=len(TOTIMS)):
    grid = StructuredGrid(2, 3, 4, np.array([10., 20., 15., 5.]), np.array([5., 10., 20.]),
        np.full((3, 4), 200.), np.stack([np.full((3, 4), 190.), np.full((3, 4), 170.)]))
    transform = GridTransform(grid)
    bc = BoundaryConditions(np.ones(grid.shape, dtype=int))
    totims = TOTIMS[:nsteps]
    axis = TimeAxis(tuple(TimePoint(i, 0, t, t, i) for i, t in enumerate(totims)), TimeUnit.DAYS)
    values = 185.0 - np.arange(nsteps).reshape(nsteps, 1, 1, 1) * np.ones((nsteps, *grid.shape))
    values[:, 0, 0, 0] = 186.0                      # one rising cell: negative Δh must stay
    md = ModelMetadata('test', 'synthetic', 'm', TimeUnit.DAYS, hdry=-1e30, hnoflo=-999.99)
    pump = ModelDataset(grid, transform, bc, ArrayHeadSource(values, axis), md)
    steady = TimeAxis((TimePoint(0, 0, 0., 0., 0),), TimeUnit.DAYS)
    base = ModelDataset(grid, transform, bc, ArrayHeadSource(np.ones((1, *grid.shape)) * 185, steady), md)
    return pump, base


def _window(qtbot, nsteps=len(TOTIMS)):
    pump, base = _datasets(nsteps)
    win = MainWindow(pump, base, BaselineMapping(steady_baseline_index=0))
    qtbot.addWidget(win)
    win.show()
    qtbot.waitUntil(lambda: win.bundle is not None and win._display_clim is not None
                    and not win._scale_pending and not win._head_scale_pending, timeout=20000)
    # controllable timer + clock
    c = win.playback
    c.timer.stop()
    c.timer.timeout.disconnect(c._tick)
    c.timer = FakeTimer()
    c.timer.timeout.connect(c._tick)
    c.clock = FakeClock()
    return win


def _tick(qtbot, win, expect):
    win.playback.clock.t += 1.0 / win.playback.speed
    win.playback.timer.fire()
    qtbot.waitUntil(lambda: win.bundle.time_index == expect and win.playback._waiting is None, timeout=10000)


# ---- controller (1–8) -----------------------------------------------------

def test_play_from_first_and_intermediate_step():
    c, timer, clock, req = make_ctrl()
    c.play()
    assert c.state == PLAYING and timer.running
    advance(c, timer, clock, req)
    assert req == [1] and c.position == 1
    c2, t2, k2, r2 = make_ctrl(position=3)
    c2.play()
    advance(c2, t2, k2, r2)
    assert r2 == [4]


def test_pause_keeps_last_displayed_frame():
    c, timer, clock, req = make_ctrl()
    c.play(); advance(c, timer, clock, req); advance(c, timer, clock, req)
    clock.t += 0.2; timer.fire()            # step 3 requested, not yet displayed
    assert c._waiting == 3
    c.pause()
    assert c.state == PAUSED and c.position == 2 and c._waiting is None and not timer.running


def test_stop_returns_to_first_frame():
    c, timer, clock, req = make_ctrl(position=4)
    c.play(); c.stop()
    assert c.state == STOPPED and req[-1] == 0 and not timer.running


def test_next_prev_clamp_at_boundaries():
    c, _t, _k, req = make_ctrl(position=0)
    c.step(-1)
    assert req == []
    c.step(+1); c.frame_displayed(1)
    assert req == [1] and c.position == 1
    c.bind(6, 5)
    c.step(+1)
    assert req == [1]
    c.step(-1)
    assert req[-1] == 4


def test_loop_first_follows_last():
    c, timer, clock, req = make_ctrl(n=3)
    c.set_loop(True)
    c.play()
    for _ in range(4):
        advance(c, timer, clock, req)
    assert req == [1, 2, 0, 1] and c.state == PLAYING


def test_auto_stop_at_end_without_loop():
    c, timer, clock, req = make_ctrl(n=3)
    c.play()
    advance(c, timer, clock, req); advance(c, timer, clock, req)
    assert c.position == 2 and c.state == PAUSED and not timer.running


@pytest.mark.parametrize('speed', SPEEDS)
def test_all_speeds_interval_and_skip_accounting(speed):
    c, timer, clock, req = make_ctrl(n=60)
    c.set_speed(speed)
    assert timer.interval == round(1000 / speed)
    c.play()
    advance(c, timer, clock, req)               # on time: no skips
    assert req == [1] and c.dropped == 0
    advance(c, timer, clock, req, dt=3.0 / speed)   # rendering lagged by 2 extra steps
    assert req[-1] == 4 and c.dropped == 2
    with pytest.raises(ValueError):
        c.set_speed(3)


def test_lagging_render_still_shows_last_frame():
    c, timer, clock, req = make_ctrl(n=6)
    c.play()
    advance(c, timer, clock, req, dt=100.0)
    assert req == [5] and c.position == 5 and c.state == PAUSED


def test_single_step_model_cannot_play():
    c, timer, _k, req = make_ctrl(n=1)
    c.play()
    assert not c.can_play and c.state == STOPPED and not timer.running and req == []


def test_buffering_until_frame_arrives_and_read_error_stops():
    c, timer, clock, req = make_ctrl()
    states = []
    c.state_changed.connect(states.append)
    c.play()
    clock.t += 0.2; timer.fire()
    clock.t += 0.2; timer.fire()             # still waiting for step 1
    assert c.state == BUFFERING and req == [1]
    c.frame_displayed(1)
    assert c.state == PLAYING
    c.fail('read error')
    assert c.state == STOPPED and states[-1].startswith('Error | playback stopped')


# ---- coordinator (13–15) -----------------------------------------------------

def test_cache_is_bounded_and_prefetch_queue_bounded(qtbot):
    pump, base = _datasets()
    co = FrameCoordinator()
    co.bind(pump, base, BaselineMapping(steady_baseline_index=0))
    got = []
    co.frame_ready.connect(got.append)
    co.request(0)
    qtbot.waitUntil(lambda: bool(got), timeout=10000)
    one = bundle_nbytes(got[0])
    co.cache_limit_bytes = int(one * 2.5)
    co.prefetch([1, 2, 3, 4, 5])
    assert len(co.prefetch_queue) <= 3
    qtbot.waitUntil(lambda: not co.active and not co.prefetch_queue, timeout=10000)
    assert co.prefetched == 3
    assert co.cache_bytes <= co.cache_limit_bytes and len(co.cache) == 2
    assert co.max_cache_bytes <= co.cache_limit_bytes
    assert list(co.cache) == [2, 3]          # LRU kept the newest read-aheads
    co.shutdown()


def test_slow_reads_drop_stale_requests(qtbot, monkeypatch):
    import pump_viewer.ui.coordinator as mod
    real = mod.compute_bundle
    def slow(*a, **k):
        time.sleep(0.15)
        return real(*a, **k)
    monkeypatch.setattr(mod, 'compute_bundle', slow)
    pump, base = _datasets()
    co = FrameCoordinator()
    co.bind(pump, base, BaselineMapping(steady_baseline_index=0))
    got = []
    co.frame_ready.connect(got.append)
    for i in (1, 2, 3, 4):
        co.request(i)
    qtbot.waitUntil(lambda: not co.active and co.pending is None, timeout=10000)
    qtbot.wait(50)
    assert [b.time_index for b in got] == [4]   # stale 1–3 never displayed
    co.shutdown()


# ---- window (8–12, 16–20) ---------------------------------------------------

def test_window_playback_follows_nonuniform_totim(qtbot):
    win = _window(qtbot)
    assert win.play_button.isEnabled() and win.frame_label.text() == 'Frame 1 / 6'
    win.play_button.click()
    assert win.playback.state == PLAYING
    for k in range(1, 6):
        _tick(qtbot, win, k)
        assert win.bundle.totim == TOTIMS[k]
        assert win.slider.value() == k and win.frame_label.text() == f'Frame {k+1} / 6'
        assert f'TOTIM {TOTIMS[k]:g}' in win.time_label.text()
    assert win.playback.state == PAUSED          # auto-stop on the last saved step
    assert win.statusBar().currentMessage().startswith('Paused')
    win.close()


def test_window_single_step_disables_controls(qtbot):
    win = _window(qtbot, nsteps=1)
    for b in (win.play_button, win.prev_button, win.next_button, win.stop_button):
        assert not b.isEnabled()
    win.close()


def test_manual_slider_pauses_playback(qtbot):
    win = _window(qtbot)
    win.play_button.click()
    _tick(qtbot, win, 1)
    win.slider.sliderPressed.emit()
    assert win.playback.state == PAUSED
    win.request_frame(4)
    qtbot.waitUntil(lambda: win.bundle.time_index == 4, timeout=10000)
    assert win.playback.position == 4
    win.close()


def test_layer_and_mode_change_stop_but_keep_time(qtbot):
    win = _window(qtbot)
    win.play_button.click()
    _tick(qtbot, win, 1); _tick(qtbot, win, 2)
    win.layer_box.setCurrentIndex(1)
    assert win.playback.state == PAUSED and win.bundle.time_index == 2
    win.play_button.click()
    _tick(qtbot, win, 3)
    win.mode_box.setCurrentIndex(1)              # Drawdown
    assert win.playback.state == PAUSED
    qtbot.waitUntil(lambda: win.state.data_mode == 'drawdown', timeout=10000)
    assert win.bundle.time_index == 3 and win.slider.value() == 3
    win.close()


def test_camera_scale_actors_stable_and_data_unchanged(qtbot):
    win = _window(qtbot)
    win.mode_box.setCurrentIndex(1)
    qtbot.waitUntil(lambda: win.state.data_mode == 'drawdown' and not win._scale_pending, timeout=20000)
    cam_map = win.map_plot.camera_position
    cam_3d = win.block_plot.camera_position
    clim = win._display_clim
    n_map = len(win.map_plot.renderer.actors)
    n_3d = len(win.block_plot.renderer.actors)
    win.play_button.click()
    for k in range(1, 6):
        _tick(qtbot, win, k)
        assert win._display_clim == clim
        assert len(win.map_plot.renderer.actors) == n_map
        assert len(win.block_plot.renderer.actors) == n_3d
    assert win.map_plot.camera_position == cam_map
    assert win.block_plot.camera_position == cam_3d
    dd = win.bundle.drawdown
    assert dd[0, 0, 0] < 0                       # rising cell: negative Δh not zeroed
    expected = 185.0 - (185.0 - 5.0)
    assert dd[1, 2, 3] == pytest.approx(expected)  # exact values, no interpolation
    win.close()


def test_observation_marker_and_selection_follow_playback(qtbot):
    win = _window(qtbot)
    seen = []
    orig = win.observation_panel.set_totim
    win.observation_panel.set_totim = lambda t: (seen.append(t), orig(t))
    win.play_button.click()
    for k in range(1, 4):
        _tick(qtbot, win, k)
    assert seen[-3:] == [TOTIMS[1], TOTIMS[2], TOTIMS[3]]
    win.close()


def test_close_during_playback_is_safe(qtbot):
    win = _window(qtbot)
    win.play_button.click()
    win.playback.clock.t += 0.2
    win.playback.timer.fire()                   # a read is in flight
    win.close()
    assert win.playback.state == STOPPED and not win.playback.timer.isActive()
    qtbot.wait(100)


def test_auto_render_timer_paused_only_while_playing(qtbot):
    win = _window(qtbot)
    timers = [getattr(p, 'render_timer', None) for p in (win.map_plot, win.block_plot)]
    timers = [t for t in timers if t is not None]
    win.play_button.click()
    assert all(not t.isActive() for t in timers)
    win.play_button.click()                       # pause
    assert win.playback.state == PAUSED
    assert all(t.isActive() for t in timers)
    win.close()


def test_contour_quad_preselection_matches_bruteforce():
    """Per-level quad preselection keeps every crossing (segment counts per level)."""
    from pump_viewer.ui import contours
    pump, _ = _datasets()
    rng = np.random.default_rng(3)
    vals = rng.normal(0, 2, (3, 4)); valid = np.ones((3, 4), bool); valid[0, 0] = False
    got = dict(contours.contour_segments(pump, vals, valid, 0.5))
    z = np.stack((vals[:-1, :-1], vals[:-1, 1:], vals[1:, 1:], vals[1:, :-1]), axis=2).reshape(-1, 4)
    good = (valid[:-1, :-1] & valid[:-1, 1:] & valid[1:, 1:] & valid[1:, :-1]).reshape(-1)
    z = z[good]
    lo, hi = z.min(), z.max()
    for index in range(int(np.floor(lo / 0.5)) + 1, int(np.floor(hi / 0.5)) + 1):
        level = index * 0.5
        a, b = z, np.roll(z, -1, axis=1)
        cross = ((a <= level) & (b > level)) | ((b <= level) & (a > level))
        expected = int(np.sum(cross.sum(axis=1) // 2))
        n = len(got[level]) if level in got else 0
        assert n == expected, level
