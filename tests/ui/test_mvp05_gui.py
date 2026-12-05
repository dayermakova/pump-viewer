"""MVP-05: linked concentration startup and delayed contour callback teardown."""
from types import SimpleNamespace as NS

from pump_viewer.transport_batch import _start_concentration_window
from tests.io.mf6.test_mvp05 import plume  # share synthetic MF6 fixture
from tests.ui.test_v1_stage9_4 import _window


def test_start_concentration_at_own_saved_totim(qtbot, plume, tmp_path):
    pump, component = plume
    args = NS(layer=2, pmwin=None, modflow=str(tmp_path / 'mfsim.nam'), baseline=None, totim=100.)
    flow, window = _start_concentration_window(args, pump, None, None, component)
    qtbot.addWidget(flow)
    qtbot.addWidget(window)
    try:
        qtbot.waitUntil(lambda: window.bundle is not None and window._display_clim is not None,
                        timeout=20000)
        assert window.bundle.totim == 100.
        assert window.state.primary_layer == 1
        assert window.mode_box.currentText() == 'Concentration'
        assert 'MF6 GWT concentration' in window.windowTitle()
        assert flow.state.data_mode == 'head'
    finally:
        flow.close()


def test_contour_timer_cancelled_on_window_close(qtbot, tmp_path):
    w = _window(qtbot, tmp_path)
    w._schedule_relabel()
    assert w._label_timer.isActive()
    w.close()
    assert not w._label_timer.isActive()
    w._schedule_relabel()
    assert not w._label_timer.isActive()
    w._relabel_if_view_changed()  # a queued callback must never touch a closed VTK window
    assert w._map_view_key() is None
    qtbot.wait(150)
