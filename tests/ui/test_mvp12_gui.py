import json
from types import SimpleNamespace
from PySide6.QtGui import QPixmap
from PySide6.QtCore import Qt
from pump_viewer.ui.gis_dialog import GISDialog
from pump_viewer import gis_cli


def test_gis_dialog_preview_and_size(qtbot,monkeypatch):
    from PySide6.QtCore import QByteArray,QBuffer,QIODevice
    pix=QPixmap(400,200); pix.fill(Qt.GlobalColor.white); buf=QBuffer(); buf.open(QIODevice.OpenModeFlag.WriteOnly); pix.save(buf,'PNG'); raw=bytes(buf.data()); buf.close()
    def preview(a):
        assert a.disv and a.layer==1 and a.step==1
        return raw,dict(totim=1,contour_features=2,valid_cells=8,crs='EPSG:3763')
    monkeypatch.setattr(gis_cli,'preview',preview)
    d=GISDialog(project='demo',disv=True); qtbot.addWidget(d); d.resize(1000,650); d.show(); d.step.setText('1'); d.refresh()
    assert '2 lines' in d.status.text(); assert not d.image.pixmap().isNull(); assert d.image.width()>d.width()*.5
    assert d.image.pixmap().height()<=d.image.height()
