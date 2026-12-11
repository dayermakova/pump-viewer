"""Small native dialog/worker smoke without constructing the main VTK renderer."""
import numpy as np
from threading import Event
from pump_viewer.core import (ArrayHeadSource, BoundaryConditions, GridTransform,
    ModelDataset, ModelMetadata, StructuredGrid, TimeAxis, TimePoint, TimeUnit)
from pump_viewer.analysis.work import Cancelled
from pump_viewer.ui.vtk_export_dialog import VTKExportDialog


def dataset():
    g = StructuredGrid(1,1,2,[1.,2.],[3.],[[10.,11.]],[[[5.,6.]]])
    axis = TimeAxis((TimePoint(0,0,1.,1.,0),TimePoint(1,0,2.,2.,1)),TimeUnit.DAYS)
    return ModelDataset(g,GridTransform(g),BoundaryConditions(np.ones(g.shape,int)),
        ArrayHeadSource(np.array([[[[8.,9.]]],[[[7.,8.]]]]),axis),
        ModelMetadata('dialog','synthetic','m',TimeUnit.DAYS))


def test_vtk_dialog_exports_in_worker(qtbot, tmp_path):
    dialog = VTKExportDialog(None, dataset(), None, None, 1)
    qtbot.addWidget(dialog)
    dialog.destination.setText(str(tmp_path/'output'))
    qtbot.waitUntil(dialog.export_button.isEnabled, timeout=3000)
    assert not dialog.drawdown.isEnabled()
    dialog.range_mode.setCurrentIndex(1)  # displayed state only
    try:
        dialog._start()
        qtbot.waitUntil(lambda: dialog._worker is None, timeout=10000)
        assert dialog._result is not None, dialog.status.text()
        assert dialog._result.frame_count == 1
        assert dialog._result.pvd.is_file() and dialog.folder_button.isEnabled()
    finally:
        dialog.shutdown()


def test_vtk_dialog_cancel_waits_for_worker(qtbot, tmp_path, monkeypatch):
    from pump_viewer.ui import vtk_export_worker
    entered = Event()
    def slow(*args, cancel=None, **kwargs):
        entered.set()
        if cancel.wait(10):
            raise Cancelled('cancelled')
        raise RuntimeError('cancel was not received')
    monkeypatch.setattr(vtk_export_worker,'export_vtk_timeseries',slow)
    dialog = VTKExportDialog(None, dataset(), None, None, 0)
    qtbot.addWidget(dialog)
    dialog.destination.setText(str(tmp_path/'output'))
    try:
        dialog._start()
        qtbot.waitUntil(entered.is_set, timeout=5000)
        dialog.reject()  # Escape / close requests cancellation, not destruction
        qtbot.waitUntil(lambda: dialog._worker is None, timeout=5000)
        assert dialog._result is None and dialog.status.text().startswith('Cancelled')
        assert not (tmp_path/'output').exists()
    finally:
        dialog.shutdown()


def test_dialog_close_intent_is_deferred(qtbot, tmp_path, monkeypatch):
    from pump_viewer.ui import vtk_export_worker
    entered=Event()
    def slow(*args, cancel=None, **kwargs):
        entered.set()
        if cancel.wait(10): raise Cancelled('cancelled')
        raise RuntimeError('missing cancellation')
    monkeypatch.setattr(vtk_export_worker,'export_vtk_timeseries',slow)
    dialog=VTKExportDialog(None,dataset(),None,None,0)
    qtbot.addWidget(dialog); dialog.show()
    dialog.destination.setText(str(tmp_path/'Путь с пробелами'))
    dialog._start(); qtbot.waitUntil(entered.is_set,timeout=5000)
    dialog.close()
    qtbot.waitUntil(lambda: dialog._worker is None,timeout=5000)
    assert not dialog.isVisible() and not (tmp_path/'Путь с пробелами').exists()
