from pump_viewer.ui import zonebudget_dialog as ui


def test_zonebudget_dialog(qtbot,monkeypatch):
    r=dict(totim=1.,warning='saved rates',components=[dict(zone=1,component='CHD',inflow=1.,outflow=0.,net=1.)],transfers=[dict(from_zone=1,to_zone=2,rate=1.)],totals=[dict(zone=1,inflow=1.,outflow=1.,net=0.,percent_discrepancy=0.)])
    def load(project,*args,**kwargs):
        if project=='bad': raise ValueError('bad project')
        return r
    monkeypatch.setattr(ui,'calculate',load)
    d=ui.ZoneBudgetDialog(project='ok',time=1.); qtbot.addWidget(d); d.refresh()
    assert d.result is r and d.save.isEnabled() and not d.image.pixmap().isNull()
    assert all(t.rowCount()==1 for t in d.tables.values())
    d.project.setText('bad'); d.refresh(); assert d.result is None and not d.save.isEnabled()
