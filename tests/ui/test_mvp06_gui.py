import gc
import weakref
import numpy as np
from PySide6.QtCore import QEvent
from PySide6.QtWidgets import QApplication
from pump_viewer.ui.main_window import _weak_callback
from pump_viewer.ui.scenario_compare import ComparisonDialog
from pump_viewer.io.modflow.scenario_compare import Comparison
from tests.ui.test_v1_stage4 import _flow, write_ucn, frames, RECS, write_btn, icbund


def test_render_callback_does_not_retain_linked_window(qtbot,tmp_path):
    write_ucn(tmp_path/'MT3D001.UCN',frames(),RECS); write_btn(tmp_path,icbund())
    win=_flow(qtbot,tmp_path)
    retained=[]; refs=[]
    try:
        for _ in range(3):
            cw=win.open_concentration('MT3D001')
            qtbot.waitUntil(lambda: cw.bundle is not None,timeout=20000)
            # Simulate VTK retaining a callback independently of Qt ownership.
            retained.append(_weak_callback(cw._schedule_relabel)); refs.append(weakref.ref(cw))
            cw._schedule_relabel(); cw.close(); del cw
            QApplication.sendPostedEvents(None,QEvent.Type.DeferredDelete); gc.collect()
        assert all(r() is None for r in refs)
        for callback in retained: callback()
    finally: win.close()


def test_comparison_dialog_refresh(qtbot,monkeypatch):
    import pump_viewer.ui.scenario_compare as ui
    r=Comparison(np.ma.array([[1.]]),np.array([1.]),np.array([1.]),dict(quantity='head',units='m',layer=1,totim=1.,time_unit='days',color_limits=[-1.,1.],statistics_layer=dict(count=1,min=1,max=1,mean=1,rms=1)))
    monkeypatch.setattr(ui,'compare',lambda *a,**kw:r)
    dlg=ComparisonDialog(scenario_a='a',scenario_b='b'); qtbot.addWidget(dlg)
    dlg.refresh(); assert dlg.result is r and dlg.save.isEnabled() and not dlg.image.pixmap().isNull()
    dlg.time.setText('bad'); dlg.refresh(); assert dlg.result is None and not dlg.save.isEnabled()


def test_coordinator_cached_delivery_cancelled_on_shutdown(qtbot):
    from pump_viewer.ui.coordinator import FrameCoordinator
    from tests.ui.test_v1_stage3 import _datasets
    pump, base = _datasets()
    co = FrameCoordinator(); co.bind(pump)
    frames = []; co.frame_ready.connect(frames.append)
    try:
        co.request(0)
        qtbot.waitUntil(lambda: len(frames) == 1, timeout=10000)
        co.request(0)
        assert co._cache_timer.isActive()
        co.shutdown()
        assert not co._cache_timer.isActive() and co._cached_payload is None
        qtbot.wait(50)
        assert len(frames) == 1
    finally:
        co.shutdown(); pump.close(); base.close()
