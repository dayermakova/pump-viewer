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
    monkeypatch.setattr(ui.d,'Project',Project)
    dialog=ui.DisvDialog(project='ok'); qtbot.addWidget(dialog); dialog.refresh()
    assert not dialog.image.pixmap().isNull() and 'mean' in dialog.summary.text()
    dialog.xy.setText('1 .3'); dialog.refresh(); assert 'Cell2D 1' in dialog.summary.text()
    dialog.project.setText('bad'); dialog.refresh(); assert dialog.image.pixmap().isNull() and 'bad project' in dialog.summary.text()
