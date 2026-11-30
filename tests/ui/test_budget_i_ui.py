import json
import importlib.util
from pathlib import Path
from pump_viewer.io.budget import BudgetProject
from pump_viewer.ui.budget_panel import BudgetPanel, export_png
from pump_viewer.io.pmwin import PmwinAdapter


def test_budget_panel_and_png(qtbot,tmp_path):
    root=Path(__file__).resolve().parents[2]
    spec=importlib.util.spec_from_file_location('budget_ui_fixture',root/'build/make_ci_fixture.py')
    m=importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
    path,_=m.make_fixture(tmp_path); ds=PmwinAdapter(path).load()
    try:
        panel=BudgetPanel(); qtbot.addWidget(panel); panel.bind(ds)
        assert panel.step.count()==2 and panel.table.rowCount()==6
        assert panel.table.item(5,3).text()=='0,00 %'
        assert 'Listing' in panel.chart.data[2] and 'CONSTANT HEAD' in panel.status.text()
        panel.sync_head((1,0)); assert panel.current_key==(1,0)
        with qtbot.waitSignal(panel.step_changed,timeout=1000) as sig: panel.step.setCurrentIndex(0)
        assert sig.args==[(0,0)]
        assert 'No heads' in panel.status.text()
        for view in ('chart','table'):
            p=tmp_path/(view+'.png'); export_png(panel.project,(1,0),p,view=view)
            assert p.read_bytes().startswith(b'\x89PNG')
            assert json.loads(Path(str(p)+'.json').read_text())['totim']==12
        panel.scope.setCurrentIndex(1)  # layer 1: zero lateral fluxes in CBC
        assert 'CBC' in panel.chart.data[2]
        for i in range(panel.table.rowCount()):
            for j in range(1,4):
                assert panel.table.item(i,j).text() not in ('-0','−0')
        for view in ('chart','table'):
            p=tmp_path/('layer-'+view+'.png'); export_png(panel.project,(1,0),p,scope='layer',number=0,view=view)
            assert p.read_bytes().startswith(b'\x89PNG')
            meta=json.loads(Path(str(p)+'.json').read_text())
            assert meta['source_kind']=='cbc'
        (path/'budget.dat').unlink(); panel.bind(ds)
        assert panel.scope.count()==1 and 'Layer and zone budgets unavailable' in panel.status.text()
    finally: ds.close()
