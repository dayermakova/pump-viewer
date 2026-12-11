"""V1 stage 9.3: scientific QC masks, MT3DMS / porosity / deformation backlog, export sources.
All result files are SYNTHETIC fixtures (not synthetic)."""
import dataclasses
import json
from pathlib import Path
from types import SimpleNamespace
import numpy as np
import pytest
from pump_viewer.core import ModelDataset
from pump_viewer.qc import field_validity, overlay_categories, legend_html
from pump_viewer.ui.main_window import MainWindow
from tests.io.deformation.deformation_writer import write_records, fixture_records
from tests.io.deformation.test_deformation import SHAPE, flow_dataset
from tests.io.mt3dms.ucn_writer import write_ucn

RECS = [(1, 1, 1, 0.5), (3, 1, 1, 2.5), (7, 2, 2, 10.0)]


def _fake(q, ib):
    return SimpleNamespace(metadata=SimpleNamespace(quantity=q, hdry=None, hnoflo=None),
                           boundaries=SimpleNamespace(ibound=ib))


def test_porosity_categories_are_never_valid():
    ib = np.ones((1, 2, 3), int); ib[0, 1, 2] = 0
    v = np.array([[[0.3, 0.0, 1.7], [np.nan, -0.1, 0.2]]])
    q = field_validity(_fake('porosity', ib), v)
    assert q.valid.tolist() == [[[True, False, False], [False, False, False]]]
    assert q.zero[0, 0, 1] and q.suspect[0, 0, 2] and q.suspect[0, 1, 1] and q.missing[0, 1, 0]
    assert q.inactive[0, 1, 2]
    assert v[0, 0, 2] == 1.7                                   # raw value kept, never clipped
    assert overlay_categories(_fake('porosity', ib), q) == ('zero', 'suspect', 'missing')
    assert 'excluded from the scale' in legend_html(('zero',))


def test_concentration_constant_and_valid_zero():
    ib = np.ones((1, 1, 3), int); ib[0, 0, 1] = -1; ib[0, 0, 2] = 0
    q = field_validity(_fake('concentration', ib), np.array([[[0.0, 2.0, 5.0]]]))
    assert q.valid[0, 0, 0]                                    # a true zero stays a valid value
    assert q.constant[0, 0, 1] and q.valid[0, 0, 1]            # constant: valid value, marked separately
    assert q.inactive[0, 0, 2] and not q.valid[0, 0, 2]


def _btn(d, icb):
    flopy = pytest.importorskip('flopy')
    import warnings
    with warnings.catch_warnings():
        warnings.simplefilter('ignore')
        mf = flopy.modflow.Modflow('m', model_ws=str(d))
        flopy.modflow.ModflowDis(mf, nlay=SHAPE[0], nrow=SHAPE[1], ncol=SHAPE[2])
        mt = flopy.mt3d.Mt3dms('t', model_ws=str(d), modflowmodel=mf)
        flopy.mt3d.Mt3dBtn(mt, icbund=icb, prsity=0.3, sconc=0., ncomp=1, mcomp=1,
                           nlay=SHAPE[0], nrow=SHAPE[1], ncol=SHAPE[2], laycon=1)
        mt.write_input()


def _project(d, btn=True):
    yy, xx = np.mgrid[0:SHAPE[1], 0:SHAPE[2]]
    c = np.stack([np.stack([xx * 0.5 + k + t for k in range(SHAPE[0])]) for t in range(3)]).astype(np.float32)
    c[:, 0, 0, 0] = 0.0
    write_ucn(d / 'MT3D001.UCN', c, RECS)
    if btn:
        icb = np.ones(SHAPE, int); icb[0, 0, 5] = -1
        _btn(d, icb)
    recs, _, _ = fixture_records(*SHAPE)
    write_records(d / 'model.sub_out', recs)
    ds = flow_dataset(d)
    por = np.full(SHAPE, 0.25) + 0.02 * xx[None]
    por[0, 1, 1] = 0.0; por[0, 2, 2] = 1.7; por[0, 4, 4] = np.nan
    por.setflags(write=False)
    md = dataclasses.replace(ds.metadata, effective_porosity=por, porosity_source='Project effective porosity: test')
    return ModelDataset(ds.grid, ds.transform, ds.boundaries, ds.heads, md), por


def _ready(qtbot, w):
    qtbot.addWidget(w); w.show()
    qtbot.waitUntil(lambda: w.bundle is not None and w._display_clim is not None
                    and not w._head_scale_pending, timeout=20000)
    return w


def test_porosity_window_qc(qtbot, tmp_path):
    ds, por = _project(tmp_path)
    win = _ready(qtbot, MainWindow(ds))
    pw = _ready(qtbot, win.switch_data('porosity'))
    good = por[np.isfinite(por) & (por > 0) & (por <= 1)]
    lo, hi = pw._display_clim
    assert lo >= good.min() - 1e-12 and hi <= good.max() + 1e-12      # POR-01
    assert set(pw._qc_categories_present()) == {'zero', 'suspect', 'missing'}   # POR-02
    assert 'qc_map_zero' in pw.map_plot.actors and 'qc_map_suspect' in pw.map_plot.actors
    assert 'Zero' in pw.map_subtitle.text() and 'TOTIM' not in pw.map_subtitle.text()
    assert not pw.slider.isVisible() and not pw.play_button.isVisible()            # POR-04
    assert pw.section_panel.canvas.static
    assert not pw.plot_series_button.isEnabled()                                    # POR-05
    assert pw.selection_label.wordWrap() and pw.selection_label.maximumWidth() <= 340   # POR-03
    pw.select_cell(0, 2, 2)
    qtbot.waitUntil(lambda: 'Suspect' in pw.selection_label.text(), timeout=5000)


def test_concentration_constant_marker_and_status(qtbot, tmp_path):
    ds, _ = _project(tmp_path)
    win = _ready(qtbot, MainWindow(ds))
    cw = _ready(qtbot, win.switch_data('concentration'))
    assert 'qc_map_constant' in cw.map_plot.actors                                   # MT-04
    assert 'constant conc.' in cw.map_subtitle.text()
    cw.select_cell(0, 0, 5)
    qtbot.waitUntil(lambda: 'constant concentration' in cw.selection_label.text(), timeout=5000)
    assert 'head scale' not in cw.statusBar().currentMessage()                      # MT-05


def test_concentration_unknown_mask_warning(qtbot, tmp_path):
    ds, _ = _project(tmp_path, btn=False)
    win = _ready(qtbot, MainWindow(ds))
    cw = _ready(qtbot, win.switch_data('concentration'))
    assert 'transport mask unknown' in cw.map_subtitle.text()


def test_deformation_surface_only_and_warnings(qtbot, tmp_path):
    ds, _ = _project(tmp_path)
    win = _ready(qtbot, MainWindow(ds))
    sw = _ready(qtbot, win.switch_data('subsidence'))
    # DEF-01: block body neutral (NaN), colour only on the upward land-surface faces
    for mesh in sw.block_meshes:
        assert np.all(np.isnan(np.asarray(mesh.cell_data['value'])))
    tops = [a for n, a in sw.block_plot.actors.items() if str(n).startswith('qc_surface_')]
    assert len(tops) == 1
    b = tops[0].GetBounds()
    assert b[4] == pytest.approx(b[5])                                               # flat top only
    assert not sw.section_dock.isEnabled()                                           # DEF-05
    assert 'not confirmed' in sw.map_subtitle.text()                                 # DEF-04
    comp = _ready(qtbot, sw.switch_data('compaction'))
    assert 'not confirmed' in comp.map_subtitle.text()
    missing = [k for k in range(SHAPE[0]) if k + 1 not in comp.transport.component.result.layers_present]
    if missing:                                                                      # DEF-02
        comp.layer_box.setCurrentIndex(missing[0])
        qtbot.waitUntil(lambda: 'Missing (no compaction record)' in comp.map_subtitle.text(), timeout=10000)


def test_export_sources_and_particle_layers(tmp_path):
    from pump_viewer.animation.exporter import source_list
    (tmp_path / 'm.nam').write_text('x'); (tmp_path / 'budget.dat').write_bytes(b'0')
    (tmp_path / 'heads.dat').write_bytes(b'0')
    pump = SimpleNamespace(metadata=SimpleNamespace(source_files=(str(tmp_path / 'heads.dat'),)))
    spec = SimpleNamespace(mode='drawdown')
    src = source_list(pump, None, spec, None, '/data/reference-heads.npz')
    roles = {Path(s['path']).name if s['path'] else None: s['role'] for s in src}
    assert 'baseline' in roles['reference-heads.npz']                                  # EXP-02
    assert 'CBC' in roles['budget.dat'] and 'NAM' in roles['m.nam']
    res = SimpleNamespace(metadata={'cbc_path': str(tmp_path / 'budget.dat'), 'porosity_origin': 'assumed default'})
    src = source_list(pump, None, spec, res, '/data/reference-heads.npz')
    assert any('pathline velocities' in s['role'] for s in src)
    assert any('porosity' in s['role'] for s in src)
