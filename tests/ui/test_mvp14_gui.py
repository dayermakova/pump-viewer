"""GUI enum compatibility and run-dialog lifecycle regressions."""
import ast
from pathlib import Path
from PySide6 import QtCore,QtGui,QtWidgets
from pump_viewer.ui.run_dialog import RunDialog
from pump_viewer.io.runner import engine


def test_dialog_enum_members_and_layout(qtbot):
    root=Path(__file__).resolve().parents[2]/'src/pump_viewer/ui'
    for name in ('gis_dialog','report_dialog','run_dialog','disv_dialog','modpath_dialog','calibration_dialog','zonebudget_dialog','diagnostics_dialog','background'):
        tree=ast.parse((root/f'{name}.py').read_text())
        for node in ast.walk(tree):
            if not isinstance(node,ast.Attribute) or not isinstance(node.value,ast.Attribute) or not isinstance(node.value.value,ast.Name): continue
            base=node.value.value.id
            if base!='Qt' and not base.startswith('Q'): continue
            owner=next((getattr(m,base) for m in (QtCore,QtGui,QtWidgets) if hasattr(m,base)),None)
            if owner is not None: assert hasattr(getattr(owner,node.value.attr),node.attr),f'{name}: {base}.{node.value.attr}.{node.attr}'
    d=RunDialog(project='demo/mfsim.nam'); qtbot.addWidget(d); d.resize(1000,650); d.show()
    assert d.auto.isChecked() and d.canvas.width()>200 and d.project.toolTip()=='demo/mfsim.nam'


def test_run_dialog_success_auto_open(qtbot,tmp_path,monkeypatch):
    monkeypatch.setattr(engine,'plan',lambda *a,**k:object()); opened=[]
    def run(*a,**k):
        k['on_log']('Normal termination'); return dict(status='success',workdir=str(tmp_path),error=None,viewer_args=['--modflow','test.nam'],diagnostics=[])
    monkeypatch.setattr(engine,'run',run); monkeypatch.setattr(engine,'open_results',opened.append)
    d=RunDialog(project='model'); qtbot.addWidget(d); d.show(); d.start()
    qtbot.waitUntil(lambda:d.worker is None,timeout=5000)
    assert len(opened)==1 and d.open_button.isEnabled() and 'Normal termination' in d.log.toPlainText()


def test_run_dialog_cancel(qtbot,tmp_path,monkeypatch):
    monkeypatch.setattr(engine,'plan',lambda *a,**k:object()); opened=[]
    def run(*a,**k):
        k['on_log']('Working'); k['cancel'].wait(5); return dict(status='cancelled',workdir=str(tmp_path),error='Cancelled',viewer_args=None,diagnostics=[])
    monkeypatch.setattr(engine,'run',run); monkeypatch.setattr(engine,'open_results',opened.append)
    d=RunDialog(project='model'); qtbot.addWidget(d); d.show(); d.start(); qtbot.waitUntil(lambda:'Working' in d.log.toPlainText(),timeout=5000); d.cancel()
    qtbot.waitUntil(lambda:d.worker is None,timeout=5000)
    assert not opened and not d.open_button.isEnabled() and 'CANCELLED' in d.status.text()


def test_run_dialog_close_cancels(qtbot,tmp_path,monkeypatch):
    monkeypatch.setattr(engine,'plan',lambda *a,**k:object())
    def run(*a,**k):
        k['cancel'].wait(5); return dict(status='cancelled',workdir=str(tmp_path),error='Cancelled',viewer_args=None,diagnostics=[])
    monkeypatch.setattr(engine,'run',run)
    d=RunDialog(project='model'); qtbot.addWidget(d); d.show(); d.start(); d.close()
    qtbot.waitUntil(lambda:d.worker is None,timeout=5000)
    assert d.cancel_event.is_set() and not d.isVisible()
