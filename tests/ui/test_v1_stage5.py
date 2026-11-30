"""V1 stage 5: Compaction / Subsidence in the UI. Deformation files are SYNTHETIC fixtures."""
import numpy as np
import pytest
from pump_viewer.ui.main_window import MainWindow
from pump_viewer.io.deformation import COMPACTION_NOT_FOUND, SUBSIDENCE_NOT_FOUND
from tests.io.deformation.deformation_writer import write_records, fixture_records
from tests.io.deformation.test_deformation import SHAPE, flow_dataset


def _flow(qtbot, d):
    win = MainWindow(flow_dataset(d))
    qtbot.addWidget(win)
    win.show()
    qtbot.waitUntil(lambda: win.bundle is not None and win._display_clim is not None
                    and not win._head_scale_pending, timeout=20000)
    return win


def _defo(qtbot, win, kind, units=None):
    w = win.open_deformation(kind, units)
    qtbot.addWidget(w)
    qtbot.waitUntil(lambda: w.bundle is not None and w._display_clim is not None
                    and not w._head_scale_pending, timeout=20000)
    return w


def _write(d):
    recs, tc, ts = fixture_records(*SHAPE)
    write_records(d / 'model.sub_out', recs)
    return tc, ts


def test_no_results_disables_deformation_modes(qtbot, tmp_path):
    win = _flow(qtbot, tmp_path)
    for kind, msg in (('compaction', COMPACTION_NOT_FOUND), ('subsidence', SUBSIDENCE_NOT_FOUND)):
        i = win.mode_box.findData(kind)
        assert i >= 0 and not win.mode_box.model().item(i).isEnabled()
        assert win.mode_box.itemData(i, 3) == msg          # Qt.ToolTipRole
        assert win.open_deformation(kind) is None
        assert win.statusBar().currentMessage() == msg
    assert not win.units_box.isEnabled()
    win.close()


def test_compaction_window_layers_missing_and_own_axis(qtbot, tmp_path):
    tc, _ = _write(tmp_path)
    win = _flow(qtbot, tmp_path)
    assert win.mode_box.model().item(win.mode_box.findData('compaction')).isEnabled()
    cw = _defo(qtbot, win, 'compaction')
    assert cw is not win and cw.transport.kind == 'compaction'
    assert [p.totim for p in cw.pump.heads.time_axis.points] == [10.0, 40.0, 100.0]
    assert [p.totim for p in win.pump.heads.time_axis.points] == [1.0, 2.0, 3.0, 4.0, 5.0, 6.0]  # not synced
    assert cw.slider.maximum() == 2 and cw.bundle.totim == 10.0
    cw.request_frame(1)
    qtbot.waitUntil(lambda: cw.bundle.time_index == 1, timeout=10000)
    assert cw.bundle.totim == 40.0 and win.bundle.time_index == 0   # flow window not moved
    assert 'Compaction' in cw.map_title.text() and cw._scalar_title == 'Compaction, m'
    b = cw.bundle
    assert np.allclose(b.heads[0], tc[(1, 1)].astype(np.float32))
    assert np.isnan(b.heads[1]).all()                      # layer 2 has no record: Missing, not zero
    assert np.allclose(b.heads[2], tc[(1, 3)].astype(np.float32))
    assert cw.mode_box.currentText() == 'Compaction'
    assert cw.units_box.isEnabled() and cw.units_box.currentData() == 'm'
    assert win.open_deformation('compaction') is cw                  # cached linked window
    cw.select_cell(1, 3, 4)
    assert 'missing (no record)' in cw.selection_label.text()
    win.close()


def test_subsidence_window_units_and_signs(qtbot, tmp_path):
    _, ts = _write(tmp_path)
    win = _flow(qtbot, tmp_path)
    sw = _defo(qtbot, win, 'subsidence')
    assert not sw.layer_box.isEnabled() and sw.state.primary_layer == 0
    assert 'land surface' in sw.map_title.text()
    raw = ts[0].astype(np.float32)
    assert (raw < 0).any()
    assert np.allclose(sw.bundle.heads[0], raw)            # negative kept
    assert np.isnan(sw.bundle.heads[1:]).all()
    mw = _defo(qtbot, win, 'subsidence', 'mm')
    assert mw is not sw and mw.transport.component.units == 'mm'
    assert np.allclose(mw.bundle.heads[0], raw.astype(float) * 1000.0)
    assert np.allclose(sw.bundle.heads[0], raw)            # source window unchanged
    sw.select_cell(0, 2, 5)
    sw.plot_selected_cell()
    qtbot.waitUntil(lambda: sw.observation_panel.series is not None, timeout=10000)
    assert 'Subsidence, m' in sw.observation_panel.plot.subtitle
    win.close()


def test_subsidence_series_and_playback_axis(qtbot, tmp_path):
    from pump_viewer.analysis.timeseries import cell_time_series, write_series_csv
    _, ts = _write(tmp_path)
    win = _flow(qtbot, tmp_path)
    sw = _defo(qtbot, win, 'subsidence', 'mm')
    assert sw._series_mode() == 'subsidence'
    s = cell_time_series(sw.pump, 0, 4, 6, mode='subsidence')
    assert s.units == 'mm'
    assert np.allclose(s.values, [ts[t][4, 6] * 1000.0 for t in range(3)], rtol=1e-6)
    assert list(s.times) == [10.0, 40.0, 100.0]
    p = tmp_path / "s.csv"; write_series_csv(p, s)
    txt = open(p, encoding='utf-8').read()
    assert 'subsidence_mm' in txt and 'not confirmed' in txt
    assert sw.playback.n_frames == 3 and win.playback.n_frames == 6   # own playback axes
    win.close()


MM4 = __import__('os').environ.get('PMWIN_MM4_DIR')


@pytest.mark.skipif(not MM4, reason='real mm4 project not configured')
def test_mm4_cli_reports_missing_deformation(tmp_path, capsys):
    from pump_viewer.cli import main
    assert main(['--pmwin', MM4, '--list-deformation-results']) == 0
    out = capsys.readouterr().out
    assert COMPACTION_NOT_FOUND in out and SUBSIDENCE_NOT_FOUND in out
    assert 'points only (no measurements)' in out
    for kind, msg in (('compaction', COMPACTION_NOT_FOUND), ('subsidence', SUBSIDENCE_NOT_FOUND)):
        csv = tmp_path / f'{kind}.csv'
        assert main(['--pmwin', MM4, '--data', kind, '--cell', '1', '92', '109',
                     '--export-timeseries', str(csv)]) == 3
        assert not csv.exists() and msg in capsys.readouterr().err


@pytest.mark.skipif(not MM4, reason='real mm4 project not configured')
def test_cli_deformation_export_on_mm4_geometry_with_synthetic_file(tmp_path, capsys):
    """Real mm4 geometry + a SYNTHETIC deformation file in a temp copy (symlinks); mm4 untouched."""
    import os
    from tests.io.deformation.deformation_writer import write_records
    from pump_viewer.cli import main
    proj = tmp_path / 'proj'
    proj.mkdir()
    for name in os.listdir(MM4):
        os.symlink(os.path.realpath(os.path.join(MM4, name)), proj / name)
    s = np.zeros((208, 209), np.float32); s[91, 108] = -0.0123
    c = np.zeros((208, 209), np.float32); c[91, 108] = 0.00456
    recs = [(1, 1, 5.0, 5.0, 'SUBSIDENCE', 1, s), (1, 1, 5.0, 5.0, 'LAYER COMPACTION', 2, c),
            (1, 2, 9.0, 9.0, 'SUBSIDENCE', 1, s * 2), (1, 2, 9.0, 9.0, 'LAYER COMPACTION', 2, c * 2)]
    write_records(proj / 'mm4.sub_out', recs)
    assert main(['--pmwin', str(proj), '--list-deformation-results']) == 0
    out = capsys.readouterr().out
    assert 'subsidence: mm4.sub_out' in out and 'layers [2]' in out
    csv, png = tmp_path / 's.csv', tmp_path / 's.png'
    assert main(['--pmwin', str(proj), '--data', 'subsidence', '--units', 'mm', '--cell', '1', '92', '109',
                 '--export-timeseries', str(csv), '--export-timeseries-png', str(png)]) == 0
    txt = csv.read_text(encoding='utf-8')
    rows = [l for l in txt.splitlines() if not l.startswith('#')]
    assert rows[0].startswith('totim,subsidence_mm')
    vals = [float(r.split(',')[1]) for r in rows[1:]]
    assert vals == pytest.approx([float(np.float32(-0.0123)) * 1000, float(np.float32(-0.0246)) * 1000])
    assert 'units mm' in txt and 'land surface' in txt and 'mm4.sub_out' in txt
    assert png.stat().st_size > 1000
    csv2 = tmp_path / 'c.csv'
    assert main(['--pmwin', str(proj), '--data', 'compaction', '--cell', '2', '92', '109',
                 '--export-timeseries', str(csv2)]) == 0
    rows = [l for l in csv2.read_text().splitlines() if not l.startswith('#')]
    got = [np.float32(float(r.split(',')[1])) for r in rows[1:]]
    assert got == [np.float32(0.00456), np.float32(0.00912)]          # float32 round-trip, sign/value kept
    assert main(['--pmwin', str(proj), '--data', 'compaction', '--cell', '1', '92', '109',
                 '--export-timeseries', str(csv2)]) == 0     # layer 1 has no record: empty values
    rows = [l for l in csv2.read_text().splitlines() if not l.startswith('#')]
    assert rows[1].split(',')[1] == ''
    assert os.path.islink(proj / 'mm4.nam')                    # project files are untouched symlinks


def _pt(kind, layer, row=3, col=4):
    from types import SimpleNamespace
    return SimpleNamespace(name=f'{kind[:3]}_1', kind=kind, layer=layer, row=row, column=col, inside=False,
                           has_observed=False, times=np.array([]), values=np.array([]))


def test_observation_points_without_and_with_results(qtbot, tmp_path):
    from pump_viewer.io.deformation import SIM_UNAVAILABLE
    win = _flow(qtbot, tmp_path)                                  # no deformation results
    win._draw_observation_selection = lambda *a, **k: None       # coordinates are not rendered here
    for kind in ('compaction', 'subsidence'):
        p = _pt(kind, 1 if kind == 'compaction' else None); p.inside = True
        win._observation_selected(p)
        assert win.observation_panel.series is None
        assert SIM_UNAVAILABLE in win.observation_panel.plot.empty_text
        assert 'results not found' in win.observation_panel.plot.empty_text
    win.close()
    _, ts = _write(tmp_path)
    win = _flow(qtbot, tmp_path)
    sw = _defo(qtbot, win, 'subsidence')
    sw._draw_observation_selection = lambda *a, **k: None
    p = _pt('subsidence', None, 5, 2); p.inside = True
    sw._observation_selected(p)                                  # series without a layer
    qtbot.waitUntil(lambda: sw.observation_panel.series is not None, timeout=10000)
    s = sw.observation_panel.series
    assert s.mode == 'subsidence' and s.layer == 0
    assert np.allclose(s.values, [ts[t][5, 2] for t in range(3)], rtol=1e-6)
    win.close()
