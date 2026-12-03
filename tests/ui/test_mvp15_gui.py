from pathlib import Path
import importlib.util
from pump_viewer.ui.diagnostics_dialog import DiagnosticsDialog


def test_diagnostics_dialog(qtbot,tmp_path):
    root=Path(__file__).resolve().parents[2]; spec=importlib.util.spec_from_file_location('fixture',root/'build/make_ci_fixture.py'); mod=importlib.util.module_from_spec(spec); spec.loader.exec_module(mod)
    p,_=mod.make_fixture(tmp_path/'fixture')
    d=DiagnosticsDialog(project=str(p),pmwin=True); qtbot.addWidget(d); d.show(); d.gradient.setText('.01'); d.refresh()
    assert d.result is not None, d.status.text()
    assert d.budget.rowCount()==2 and d.cells.rowCount()>0 and not d.image._original.isNull()
    d.flag.setCurrentText('high_gradient'); assert not d.image._original.isNull()
