from types import SimpleNamespace
from pathlib import Path
import importlib.util
from pump_viewer.ui.modpath_dialog import ModpathDialog


def test_modpath_tabs(qtbot,tmp_path):
    script=Path(__file__).resolve().parents[2]/'scripts/generate_mf6_modpath_demo.py'; spec=importlib.util.spec_from_file_location('mpdemo',script); mod=importlib.util.module_from_spec(spec); spec.loader.exec_module(mod); d=mod.synthetic(tmp_path/'demo')
    args=SimpleNamespace(pathline=str(d/'demo.mppth'),endpoint=str(d/'demo.mpend'),groups=[1],well_node=4,isochrones=[5,10],time_unit='days')
    dlg=ModpathDialog(args=args); qtbot.addWidget(dlg); dlg.refresh(); assert dlg.data is not None and 'Particles: 2' in dlg.summary.text(); assert dlg.tabs.count()==2; dlg.groups.setText('2'); dlg.refresh(); assert dlg.data is None and 'No particles' in dlg.summary.text()
