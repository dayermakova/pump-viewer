"""MVP-11 GUI worker, bounded cache and display-only LOD regressions."""
from threading import Event
from types import SimpleNamespace
import numpy as np
from PySide6.QtCore import QTimer
from pump_viewer.analysis.work import checkpoint
from pump_viewer.ui.background import LoadDialog
from pump_viewer.ui.coordinator import FrameCoordinator
from pump_viewer.ui import disv_dialog as ui


def test_load_dialog_cancel(qtbot):
    entered=Event()
    def operation():
        entered.set()
        while True:
            checkpoint('Reading')
            Event().wait(.01)
    dialog=LoadDialog(None,operation,lambda result: None); qtbot.addWidget(dialog)
    timer=QTimer(dialog); timer.timeout.connect(lambda: dialog.cancel() if entered.is_set() else None); timer.start(10)
    try: assert dialog.load() is None and dialog.finished_job and entered.is_set()
    finally: timer.stop()


def test_disv_cancel_discards_stale_result(qtbot,monkeypatch):
    entered=Event()
    def operation(session,args):
        entered.set()
        while True:
            checkpoint('Reading'); Event().wait(.01)
    monkeypatch.setattr(ui,'render_request',operation)
    dialog=ui.DisvDialog(project='dummy'); qtbot.addWidget(dialog); dialog.refresh()
    qtbot.waitUntil(entered.is_set,timeout=5000); dialog.cancel()
    qtbot.waitUntil(lambda: dialog._job is None,timeout=5000)
    assert dialog.summary.text()=='Cancelled'
    monkeypatch.setattr(ui,'render_request',lambda *_:dict(time=2.,summary='new frame'))
    dialog.refresh(); qtbot.waitUntil(lambda: dialog._job is None,timeout=5000)
    assert dialog.summary.text()=='new frame'; dialog.close()


def test_oversized_frame_not_cached(qtbot):
    c=FrameCoordinator(); c.cache_limit_bytes=8
    try:
        c._store(0,SimpleNamespace(heads=np.ones((2,2)),valid_mask=np.ones((2,2),bool),drawdown=None))
        assert not c.cache and c.cache_bytes==0
    finally:c.shutdown()


def test_structured_lod_keeps_original_values():
    from pump_viewer.core import StructuredGrid, GridTransform, BoundaryConditions
    from pump_viewer.ui.geometry import block_layer,set_values
    grid=StructuredGrid(1,3,4,np.ones(4),np.ones(3),np.ones((3,4))*10,np.zeros((1,3,4)))
    ds=SimpleNamespace(grid=grid,transform=GridTransform(grid),boundaries=BoundaryConditions(np.ones(grid.shape,int)))
    mesh=block_layer(ds,0,1.,False,max_cells=4)
    assert mesh.n_cells==4 and int(mesh.field_data['pv_source_cells'][0])==12
    values=np.arange(12.).reshape(grid.shape); set_values(mesh,values,np.ones(grid.shape,bool))
    np.testing.assert_array_equal(mesh.cell_data['value'],values.ravel()[mesh.cell_data['source_cell_id']])
