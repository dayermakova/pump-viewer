import numpy as np
import pytest
from types import SimpleNamespace
from pump_viewer.ui import disv_dialog as ui


def test_disv_dialog(qtbot,monkeypatch):
    class Project:
        def __init__(self,path,grb=None):
            if path=='bad': raise ValueError('bad project')
            self.grid=ui.d.Grid(([(0,0),(2,0),(1,1)],),[[1,.3]],[1],[[0]],[[1]])
            self.unit=SimpleNamespace(value='days'); self.component=None
        def __enter__(self): return self
        def __exit__(self,*args): pass
        def source(self,kind):
            point=SimpleNamespace(totim=1.)
            return SimpleNamespace(time_axis=SimpleNamespace(by_index=lambda i:point,points=[point]))
        def values(self,*args): return np.ma.array([[3.]])
        def values_layer(self,*args): return np.ma.array([3.])
    monkeypatch.setattr(ui.d,'Project',Project)
    dialog=ui.DisvDialog(project='ok'); qtbot.addWidget(dialog); dialog.refresh(); qtbot.waitUntil(lambda: dialog._job is None, timeout=10000)
    assert not dialog.image.pixmap().isNull() and 'mean' in dialog.summary.text()
    dialog.xy.setText('1 .3'); dialog.refresh(); qtbot.waitUntil(lambda: dialog._job is None, timeout=10000); assert 'Cell2D 1' in dialog.summary.text()
    dialog.project.setText('bad'); dialog.refresh(); qtbot.waitUntil(lambda: dialog._job is None, timeout=10000); assert dialog.image.pixmap().isNull() and 'bad project' in dialog.summary.text()


def test_disv_canvas_fits_laptop(qtbot):
    from PySide6.QtGui import QPixmap
    from PySide6.QtCore import Qt
    dialog=ui.DisvDialog(project=''); qtbot.addWidget(dialog)
    dialog.resize(1000,650); dialog.show(); qtbot.wait(30)
    pix=QPixmap(1800,1200); pix.fill(Qt.GlobalColor.white); dialog.image.set_image(pix); qtbot.wait(30)
    assert dialog.height()<=700
    assert dialog.image.width()>=dialog.width()*.5 and dialog.image.height()>=dialog.height()*.75
    shown=dialog.image.pixmap(); assert not shown.isNull(); assert shown.width()<=dialog.image.contentsRect().width() and shown.height()<=dialog.image.contentsRect().height()
    dialog.resize(800,520); qtbot.wait(30); assert dialog.image.pixmap().height()<=dialog.image.height()
