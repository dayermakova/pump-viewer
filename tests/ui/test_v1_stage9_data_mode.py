"""V1 stage 9.2: unified Data mode (MT-01) over Head / Δh / Concentration / Compaction /
Subsidence / Effective porosity. All result files are SYNTHETIC fixtures."""
import dataclasses
import numpy as np
import pytest
from pump_viewer.core import ModelDataset
from pump_viewer.fields import MODES, LABELS, describe_fields
from pump_viewer.ui.main_window import MainWindow
from tests.io.deformation.deformation_writer import write_records, fixture_records
from tests.io.deformation.test_deformation import SHAPE, flow_dataset
from tests.io.mt3dms.ucn_writer import write_ucn

RECS = [(1, 1, 1, 0.5), (3, 1, 1, 2.5), (7, 2, 2, 10.0)]     # transport TOTIMs (own axis)


def _project(d):
    rng = np.random.default_rng(3)
    write_ucn(d / 'MT3D001.UCN', rng.uniform(0, 5, (3, *SHAPE)).astype(np.float32), RECS)
    recs, _, _ = fixture_records(*SHAPE)
    write_records(d / 'model.sub_out', recs)
    ds = flow_dataset(d)
    por = np.full(SHAPE, 0.25); por.setflags(write=False)
    md = dataclasses.replace(ds.metadata, effective_porosity=por, porosity_source='Project effective porosity: test')
    return ModelDataset(ds.grid, ds.transform, ds.boundaries, ds.heads, md)


def _ready(qtbot, w):
    qtbot.addWidget(w); w.show()
    qtbot.waitUntil(lambda: w.bundle is not None and w._display_clim is not None
                    and not w._head_scale_pending, timeout=20000)
    return w


def _keys(box):
    return [box.itemData(i) for i in range(box.count())], [box.itemText(i) for i in range(box.count())]


def test_field_contract_without_optional_sources(tmp_path):
    f = describe_fields(flow_dataset(tmp_path))
    assert tuple(f) == MODES
    assert f['head'].available and not f['drawdown'].available and 'baseline' in f['drawdown'].reason
    for m in ('concentration', 'compaction', 'subsidence', 'porosity'):
        assert not f[m].available and f[m].reason          # explicit reason, never fabricated data


def test_unified_data_mode_switching(qtbot, tmp_path):
    win = _ready(qtbot, MainWindow(_project(tmp_path)))
    f = win.fields()
    assert all(f[m].available for m in ('head', 'concentration', 'compaction', 'subsidence', 'porosity'))
    assert f['concentration'].time_axis == 'ucn' and f['concentration'].components == ('MT3D001',)
    assert f['subsidence'].layers == 'surface' and 'section' not in f['subsidence'].views
    assert f['porosity'].time_axis == 'static' and not f['porosity'].playback and not f['porosity'].time_series
    keys, texts = _keys(win.mode_box)
    assert keys == list(MODES) and texts == [LABELS[m] for m in MODES]
    # 1. from the flow window to concentration; set its own time step and VE
    cw = _ready(qtbot, win.switch_data('concentration'))
    assert cw.transport.kind == 'concentration' and cw.mode_box.currentText() == 'Concentration'
    keys, texts = _keys(cw.mode_box)
    assert texts == [LABELS[m] for m in MODES] and cw.mode_box.currentData() == 'head'
    assert keys == ['flow_head', 'flow_drawdown', 'head', 'compaction', 'subsidence', 'porosity']
    assert not cw.mode_box.model().item(1).isEnabled()           # no baseline -> Δh disabled everywhere
    cw.request_frame(2); qtbot.waitUntil(lambda: cw.bundle.time_index == 2, timeout=10000)
    cw.ve_spin.setValue(7.0)
    cam = cw.block_plot.camera_position
    # 2. concentration -> compaction through the Data box: VE and camera carried over
    cw.mode_box.setCurrentIndex(cw.mode_box.findData('compaction'))
    comp = win._transport_windows[('compaction', win.units_box.currentData())]
    _ready(qtbot, comp)
    assert cw.mode_box.currentData() == 'head'                    # source window unchanged
    assert comp.state.ve == 7.0
    assert np.allclose(np.asarray(comp.block_plot.camera_position[0]), np.asarray(cam[0]))
    # 3. back to concentration: same window, its own TOTIM kept (no nearest-TOTIM mapping)
    assert comp.switch_data('concentration') is cw and cw.bundle.time_index == 2 and cw.bundle.totim == 10.0
    assert win.bundle.time_index == 0
    # 4. subsidence: no layer selection; porosity: static (no playback, no time series)
    sw = _ready(qtbot, cw.switch_data('subsidence'))
    assert not sw.layer_box.isEnabled() and sw.mode_box.currentText().startswith('Subsidence')
    pw = _ready(qtbot, sw.switch_data('porosity'))
    assert pw.mode_box.currentText() == 'Effective porosity'
    assert not pw.play_button.isEnabled() and not pw.plot_series_button.isEnabled()
    # 5. Head from a result window raises the flow window; Δh without baseline is refused with a reason
    assert pw.switch_data('head') is win and win.state.data_mode == 'head'
    assert pw.switch_data('drawdown') is None and 'baseline' in pw.statusBar().currentMessage()
    # 6. MT-06: closing the project window closes and releases every linked window
    children = list(win._transport_windows.values())
    assert len(children) == 4
    win.close()
    assert all(getattr(w, '_closing', False) for w in children)
