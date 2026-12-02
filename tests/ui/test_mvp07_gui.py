import numpy as np
from pump_viewer.ui import calibration_dialog as ui
from pump_viewer.io.observations.calibration import Calibration


def test_calibration_dialog(qtbot,monkeypatch):
    row=dict(id='a',layer=1,row=1,column=1,totim=1.,observed=2.,calculated=3.,residual=1.,status='ok')
    result=Calibration([row],dict(statistics=dict(n=1,rmse=1.,nrmse=None),excluded=0,time_unit='days'),np.array([10.]),np.array([10.]))
    def load(project,*args,**kwargs):
        if project=='bad': raise ValueError('bad project')
        return result
    monkeypatch.setattr(ui,'calibrate',load)
    dialog=ui.CalibrationDialog(project='ok',time=1.); qtbot.addWidget(dialog)
    dialog.refresh(); assert dialog.result is result and dialog.save.isEnabled()
    for kind in ('scatter','map','timeseries'):
        dialog.plot.setCurrentText(kind); assert not dialog.image.pixmap().isNull()
    dialog.project.setText('bad'); dialog.refresh(); assert dialog.result is None and not dialog.save.isEnabled()
