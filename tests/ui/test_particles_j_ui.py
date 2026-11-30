import importlib.util
import json
from pathlib import Path
from pump_viewer.io.pmwin import PmwinAdapter
from pump_viewer.ui.main_window import MainWindow
from pump_viewer.cli import main


def fixture(tmp_path):
    root=Path(__file__).resolve().parents[2]
    spec=importlib.util.spec_from_file_location('particles_ui_fixture',root/'build/make_ci_fixture.py')
    mod=importlib.util.module_from_spec(spec); spec.loader.exec_module(mod)
    return mod.make_fixture(tmp_path)[0]


def test_particles_panel_without_cbc(qtbot,tmp_path):
    project=fixture(tmp_path); (project/'budget.dat').unlink()
    window=MainWindow(PmwinAdapter(project).load()); qtbot.addWidget(window); window.show()
    try:
        window.particle_panel.enabled.setChecked(True)
        qtbot.waitUntil(lambda: window.bundle is not None and window._head_ranges is not None,timeout=20000)
        assert 'No CBC flow data' in window.particle_panel.status.text()
        assert not window.particle_panel.results
        assert 'map' in window.map_plot.actors
        assert window.section_panel is not None
    finally: window.close()


def test_particles_overlay_and_png(qtbot,tmp_path):
    project=fixture(tmp_path); window=MainWindow(PmwinAdapter(project).load()); qtbot.addWidget(window); window.show()
    try:
        qtbot.waitUntil(lambda: window.bundle is not None and window._head_ranges is not None,timeout=20000)
        window.layer_box.setCurrentIndex(1); panel=window.particle_panel; panel.enabled.setChecked(True)
        qtbot.waitUntil(lambda: bool(panel.results),timeout=20000)
        assert panel.results[0].metadata['seed_cells']==[[2,1,2]]
        name='particles_pumping_backward'; assert name in window.map_plot.actors and name in window.block_plot.actors
        raw=panel.results[0].paths[0].points.copy(); window.ve_spin.setValue(4.)
        assert (raw==panel.results[0].paths[0].points).all()
        out=tmp_path/'particles.png'; window.export_png(out,'particles')
        assert out.read_bytes().startswith(b'\x89PNG')
        meta=json.loads(Path(str(out)+'.json').read_text()); assert meta['totim']==12 and meta['direction']=='backward'
        panel.enabled.setChecked(False); assert name not in window.map_plot.actors
        # Explicit CPU batch branch with the same fixture.
        out2=tmp_path/'cli.png'; assert main(['--pmwin',str(project),'--totim','12','--layer','2','--export-particles',str(out2)])==0
        assert out2.read_bytes().startswith(b'\x89PNG')
        (project/'budget.dat').unlink(); missing=tmp_path/'missing.png'
        assert main(['--pmwin',str(project),'--totim','12','--export-particles',str(missing)])==2
        assert not missing.exists()
    finally: window.close()


def test_k_round3_porosity_legend_wraps(qapp):
    from PySide6.QtGui import QFont
    from pump_viewer.ui.particle_view import _wrapped_legend_layout
    origin = 'assumed default; no readable project porosity found'
    for text in (origin, 'project: ' + 'very_long_path_component_' * 8):
        width = 250
        layout = _wrapped_legend_layout(text, QFont('DejaVu Sans', 11), width)
        assert layout.lineCount() > 1
        lines = [layout.lineAt(i) for i in range(layout.lineCount())]
        assert all(line.naturalTextWidth() <= width + 1 for line in lines)
        assert ''.join(text[line.textStart():line.textStart()+line.textLength()]
                       for line in lines) == text
