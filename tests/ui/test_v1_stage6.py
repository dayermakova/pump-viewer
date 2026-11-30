"""V1 stage 6: effective porosity window and particle porosity sources. SYNTHETIC fixtures."""
import dataclasses
import numpy as np
from pump_viewer.ui.main_window import MainWindow
from pump_viewer.core import ModelDataset
from tests.io.deformation.test_deformation import SHAPE, flow_dataset


def _with_porosity(d, field, source='Project effective porosity: effective_porosity.dat'):
    ds = flow_dataset(d)
    f = np.array(field, dtype=float); f.setflags(write=False)
    md = dataclasses.replace(ds.metadata, effective_porosity=f, porosity_source=source)
    return ModelDataset(ds.grid, ds.transform, ds.boundaries, ds.heads, md)


def _open(qtbot, ds):
    win = MainWindow(ds)
    qtbot.addWidget(win); win.show()
    qtbot.waitUntil(lambda: win.bundle is not None and win._display_clim is not None
                    and not win._head_scale_pending, timeout=20000)
    return win


def _field():
    f = np.empty(SHAPE)
    for k in range(SHAPE[0]):
        f[k] = 0.10 + 0.1 * k + np.arange(SHAPE[1] * SHAPE[2]).reshape(SHAPE[1:]) * 0.001
    f[0, 0, 0] = 0.0; f[0, 0, 1] = 1.7
    return f


def test_porosity_item_disabled_without_project_file(qtbot, tmp_path):
    win = _open(qtbot, flow_dataset(tmp_path))
    i = win.mode_box.findData('porosity')
    assert i >= 0 and not win.mode_box.model().item(i).isEnabled()
    assert win.open_porosity() is None
    assert win.particle_panel.porosity_source.currentData() == 'default'
    assert not win.particle_panel.porosity_source.model().item(0).isEnabled()
    assert 'Assumed default: 0.25' in win.particle_panel.porosity_note.text()
    win.close()


def test_porosity_window_values_and_cell_source(qtbot, tmp_path):
    f = _field()
    win = _open(qtbot, _with_porosity(tmp_path, f))
    pw = win.open_porosity()
    qtbot.addWidget(pw)
    qtbot.waitUntil(lambda: pw.bundle is not None and pw._display_clim is not None
                    and not pw._head_scale_pending, timeout=20000)
    assert pw.transport.kind == 'porosity' and pw.mode_box.currentText() == 'Effective porosity'
    assert np.allclose(pw.bundle.heads[2], f[2]) and pw.bundle.heads[0, 0, 1] == 1.7   # raw, not clipped
    assert win.pump.metadata.effective_porosity[0, 0, 1] == 1.7
    pw.select_cell(1, 2, 3)
    t = pw.selection_label.text()
    assert 'Source: Project porosity' in t and 'n_e 0.221 dimensionless' in t and 'TOTIM' not in t
    pw.select_cell(0, 0, 1)
    t = pw.selection_label.text()
    assert 'suspect (raw value kept)' in t and 'Assumed default 0.25' in t
    assert win.open_porosity() is pw
    # particle panel: project by default, user override, default
    pp = win.particle_panel
    assert pp.porosity_source.currentData() == 'project'
    v, o, label = pp.porosity_choice()
    assert v[0, 0, 1] == 0.25 and v[1, 2, 3] == f[1, 2, 3] and '2 active cells Assumed default' in label
    pp.porosity_source.setCurrentIndex(pp.porosity_source.findData('user')); pp.porosity.setValue(0.4)
    assert pp.porosity_choice()[0] == 0.4 and pp.porosity_choice()[2] == 'User override: 0.4'
    pp.porosity_source.setCurrentIndex(pp.porosity_source.findData('default'))
    assert pp.porosity_choice()[0] == 0.25 and 'Assumed default' in pp.porosity_note.text()
    win.close()
