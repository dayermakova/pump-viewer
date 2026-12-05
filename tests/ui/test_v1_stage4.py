"""V1 stage 4: Concentration in the UI and CLI. UCN/BTN files are SYNTHETIC fixtures."""
import os
import numpy as np
import pytest
from pump_viewer.ui.main_window import MainWindow
from pump_viewer.io.mt3dms import RESULTS_NOT_FOUND
from tests.io.mt3dms.ucn_writer import write_ucn
from tests.io.mt3dms.test_mt3dms import frames, RECS, SHAPE, flow_dataset, write_btn, icbund

MM4 = os.environ.get('PMWIN_MM4_DIR')


def _flow(qtbot, d):
    win = MainWindow(flow_dataset(d))
    qtbot.addWidget(win)
    win.show()
    qtbot.waitUntil(lambda: win.bundle is not None and win._display_clim is not None
                    and not win._head_scale_pending, timeout=20000)
    return win


def _conc(qtbot, win, cid=None):
    cw = win.open_concentration(cid)
    qtbot.addWidget(cw)
    qtbot.waitUntil(lambda: cw.bundle is not None and cw._display_clim is not None
                    and not cw._head_scale_pending, timeout=20000)
    return cw


def test_no_results_disables_concentration(qtbot, tmp_path):
    win = _flow(qtbot, tmp_path)
    i = win.mode_box.findData('concentration')
    assert i >= 0 and not win.mode_box.model().item(i).isEnabled()
    assert not win.component_box.isEnabled()
    assert win.open_concentration() is None
    assert win.statusBar().currentMessage() == RESULTS_NOT_FOUND
    win.close()


def test_concentration_window_sync_and_own_time_axis(qtbot, tmp_path):
    f = frames()
    write_ucn(tmp_path / 'MT3D001.UCN', f, RECS)
    write_btn(tmp_path, icbund())
    win = _flow(qtbot, tmp_path)
    win.request_frame(4)
    qtbot.waitUntil(lambda: win.bundle.time_index == 4, timeout=10000)
    i = win.mode_box.findData('concentration')
    assert win.mode_box.model().item(i).isEnabled()
    assert not win.component_box.isEnabled()          # single component: selector inactive
    win.mode_box.setCurrentIndex(i)                     # opens the concentration window
    cw = win._transport_windows['MT3D001']
    qtbot.addWidget(cw)
    qtbot.waitUntil(lambda: cw.bundle is not None and cw._display_clim is not None
                    and not cw._head_scale_pending, timeout=20000)
    # flow window state untouched (17)
    assert win.state.data_mode == 'head' and win.mode_box.currentData() == 'head'
    assert win.bundle.time_index == 4 and win.slider.maximum() == 5
    # own transport axis (4, 12)
    assert cw.slider.maximum() == 2 and cw.bundle.totim == 0.5
    assert cw.mode_box.currentText() == 'Concentration'
    assert cw._scalar_title == 'C, model units'
    assert 'Concentration' in cw.map_title.text()
    # exact values, masks: inactive hidden, zero + constant shown (6, 7)
    assert cw.bundle.heads[1, 2, 3] == pytest.approx(float(f[0, 1, 2, 3]))
    assert not cw.bundle.valid_mask[0, 0, 0] and cw.bundle.valid_mask[0, 1, 1]
    lo, hi = cw._display_clim
    cw.request_frame(2)
    qtbot.waitUntil(lambda: cw.bundle.time_index == 2, timeout=10000)
    assert cw._display_clim == (lo, hi)                # fixed scale across transport steps
    assert cw.bundle.totim == 10.0
    assert cw.section_panel.canvas.profile is not None and cw.section_panel.canvas.profile.totim == 10.0  # (11)
    assert 'TOTIM 10' in cw.map_subtitle.text()
    # re-opening keeps the concentration time position
    assert win.open_concentration('MT3D001') is cw and cw.bundle.time_index == 2
    cw.close(); win.close()


def test_playback_uses_transport_totim(qtbot, tmp_path):
    from tests.ui.test_v1_stage3 import FakeTimer, FakeClock
    write_ucn(tmp_path / 'MT3D001.UCN', frames(), RECS)
    win = _flow(qtbot, tmp_path)
    cw = _conc(qtbot, win)
    c = cw.playback
    c.timer.stop(); c.timer.timeout.disconnect(c._tick)
    c.timer = FakeTimer(); c.timer.timeout.connect(c._tick); c.clock = FakeClock()
    assert c.n_frames == 3
    seen = []
    cw.play_button.click()
    for k in (1, 2):
        c.clock.t += 0.2; c.timer.fire()
        qtbot.waitUntil(lambda k=k: cw.bundle.time_index == k and c._waiting is None, timeout=10000)
        seen.append(cw.bundle.totim)
    assert seen == [2.5, 10.0] and c.state == 'Paused'
    assert win.bundle.time_index == 0                  # flow window not driven by transport playback
    cw.close(); win.close()


def test_component_selector_with_two_components(qtbot, tmp_path):
    write_ucn(tmp_path / 'MT3D001.UCN', frames(1), RECS)
    write_ucn(tmp_path / 'MT3D002.UCN', frames(2)[:2], RECS[:2])
    win = _flow(qtbot, tmp_path)
    assert win.component_box.isEnabled() and win.component_box.count() == 2
    cw2 = _conc(qtbot, win, 'MT3D002')
    assert cw2.slider.maximum() == 1 and cw2.component_box.currentData() == 'MT3D002'
    assert cw2.particle_dock.isEnabled() is False
    cw2.close(); win.close()


def test_cell_series_in_concentration_window(qtbot, tmp_path):
    f = frames()
    write_ucn(tmp_path / 'MT3D001.UCN', f, RECS)
    win = _flow(qtbot, tmp_path)
    cw = _conc(qtbot, win)
    cw.select_cell(1, 2, 3)
    cw.plot_selected_cell()
    qtbot.waitUntil(lambda: cw.observation_panel.series is not None, timeout=10000)
    s = cw.observation_panel.series
    assert s.mode == 'concentration' and list(s.times) == [0.5, 2.5, 10.0]
    assert np.allclose(s.values, f[:, 1, 2, 3].astype(float))
    assert 'Concentration, model units' in cw.observation_panel.plot.subtitle
    cw.close(); win.close()


@pytest.mark.skipif(not MM4, reason='real mm4 project not configured')
def test_mm4_cli_reports_missing_transport(tmp_path, capsys):
    from pump_viewer.cli import main
    assert main(['--pmwin', MM4, '--list-transport-components']) == 0
    out = capsys.readouterr().out
    assert RESULTS_NOT_FOUND in out and 'mt3d.flo' in out and 'mm4.mt3dms' in out
    csv = tmp_path / 'c.csv'
    assert main(['--pmwin', MM4, '--data', 'concentration', '--cell', '1', '92', '109',
                 '--export-timeseries', str(csv)]) == 3
    assert not csv.exists()
    assert RESULTS_NOT_FOUND in capsys.readouterr().err


@pytest.mark.skipif(not MM4, reason='real mm4 project not configured')
def test_cli_concentration_export_on_mm4_geometry_with_synthetic_ucn(tmp_path, capsys):
    """Real mm4 geometry + a SYNTHETIC UCN in a temp copy (symlinks); mm4 itself is untouched."""
    from pump_viewer.cli import main
    proj = tmp_path / 'proj'
    proj.mkdir()
    for name in os.listdir(MM4):
        os.symlink(os.path.realpath(os.path.join(MM4, name)), proj / name)
    data = np.zeros((2, 5, 208, 209), np.float32)
    data[:, 0, 91, 108] = [1.5, 2.5]
    write_ucn(proj / 'MT3D001.UCN', data, [(1, 1, 1, 3.0), (2, 1, 1, 7.0)])
    assert main(['--pmwin', str(proj), '--list-transport-components']) == 0
    assert 'component MT3D001' in capsys.readouterr().out
    csv, png = tmp_path / 'c.csv', tmp_path / 'c.png'
    assert main(['--pmwin', str(proj), '--data', 'concentration', '--component', 'MT3D001',
                 '--cell', '1', '92', '109', '--export-timeseries', str(csv),
                 '--export-timeseries-png', str(png)]) == 0
    rows = [l for l in csv.read_text().splitlines() if not l.startswith('#')]
    assert rows[1].startswith('3,1.500000') and rows[2].startswith('7,2.500000')
    assert png.stat().st_size > 1000
    assert main(['--pmwin', str(proj), '--data', 'concentration', '--component', 'MT3D009',
                 '--cell', '1', '1', '1', '--export-timeseries', str(csv)]) == 2


def test_closed_concentration_window_is_released(qtbot, tmp_path):
    """9.6D stress: open/close a linked window repeatedly; a closed one must leave the registry and be freed."""
    import gc, weakref
    from PySide6.QtCore import QEvent
    from PySide6.QtWidgets import QApplication
    write_ucn(tmp_path / 'MT3D001.UCN', frames(), RECS)
    write_btn(tmp_path, icbund())
    win = _flow(qtbot, tmp_path)
    refs = []
    for _ in range(3):
        cw = win.open_concentration('MT3D001')
        qtbot.waitUntil(lambda: cw.bundle is not None, timeout=20000)
        refs.append(weakref.ref(cw))
        cw.close()
        assert 'MT3D001' not in win._transport_windows
        del cw
        QApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        gc.collect()
    assert all(r() is None for r in refs)
    win.close()
