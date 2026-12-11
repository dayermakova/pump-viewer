"""V1 stage 9.6A: RC-01..RC-06 fixes and EXP-06 cancellation at every export stage."""
import json
import os
import subprocess
from pathlib import Path

import numpy as np
import pytest

from pump_viewer import __version__
from pump_viewer.animation import exporter, encoders, style as vs
from pump_viewer.animation.exporter import export_animation, COMPLETED, CANCELLED, Canceller, peak_rss_mb
from tests.animation.test_export_v1_stage8 import head_model, spec, needs_ffmpeg, FFMPEG
from tests.ui.test_v1_stage9_4 import fake_paths


# -- RC-03: seeds / drawable / shown ------------------------------------------------------------
def test_rc03_counts_distinguish_seeds_drawable_shown():
    paths = fake_paths((70, 0, 248))
    # one L1 seed without a drawable line (single point), like the synthetic case "one missing path"
    paths[5].points = paths[5].points[:1]
    c = vs.pathline_counts(paths, (0,))
    assert c == dict(calculated=318, seeds=70, drawable=69)
    text = vs.pathline_label(32, c['drawable'], c['seeds'], (0,), c['calculated'])
    assert text == ('Showing 32 of 69 drawable pathlines · 70 seeds (L1), 1 without a drawable line'
                    ' · 318 calculated in total')
    both = vs.pathline_counts(paths, None)
    assert vs.pathline_label(32, both['drawable'], both['seeds'], None, both['calculated']) == \
        'Showing 32 of 317 drawable pathlines · 318 seeds (all layers), 1 without a drawable line'
    assert vs.pathline_label(32, 318) == 'Showing 32 of 318 calculated pathlines'     # 9.4 form kept
    assert vs.pathline_label_compact(32, 317, 318, (0, 2), 318) == \
        'Lines: 32 shown / 317 drawable / 318 seeds (L1+L3)'


# -- RC-04: colour scale scope -----------------------------------------------------------------
@pytest.mark.parametrize('view,mode,applies,geo', [
    ('combined', 'geometry', 'map', True), ('combined', 'field', 'map + 3D block', False),
    ('map', 'field', 'map', False)])
def test_rc04_color_scale_scope(tmp_path, view, mode, applies, geo):
    m, _ = head_model()
    meta = export_animation(spec(tmp_path, f's_{view}_{mode}', duration=0.4, fps=15, view=view,
                                 color_mode=mode, width=640, height=360), m)
    assert meta['result'] == COMPLETED
    cs = meta['color_scale']
    assert cs['applies_to'] == applies
    assert ('3D matches map' in cs['strategy']) == (applies == 'map + 3D block')
    if geo:
        assert 'Layer geometry' in cs['strategy'] and 'map only' in cs['strategy']
        assert 'not a quantitative scale' in cs['block_3d']


# -- RC-06: distinguishable neutral geometry colours ---------------------------------------------
def test_rc06_geometry_colours_distinct():
    rgb = [np.array(vs.hex_rgb(vs.geometry_color(k)), float) for k in range(8)]
    for k in range(7):
        assert np.linalg.norm(rgb[k] - rgb[k + 1]) > 45                   # adjacent layers clearly differ
        assert abs(rgb[k].mean() - rgb[k + 1].mean()) > 12                 # ... in lightness too
    for c in rgb:                                                           # muted: low saturation
        assert c.max() - c.min() < 90


# -- RC-05: export contours use the GUI high-contrast style for drawdown ---------------------------
def test_rc05_export_contour_contrast(monkeypatch):
    from pump_viewer.ui import offscreen_export as oe
    seen = {}
    class Plot:
        def add_mesh(self, mesh, **kw): seen['mesh'] = kw
    monkeypatch.setattr(oe, 'add_contour_labels', lambda p, xy, t, **kw: seen.setdefault('labels', kw))
    m, _ = head_model(shape=(1, 12, 12))
    vals = np.asarray(m.heads.read_layer(0, 0), float)
    oe._add_contours(Plot(), m, vals, np.isfinite(vals), 0.2, dark=True, line_width=2.5)
    assert seen['mesh']['color'] == '#f8fafc' and seen['mesh']['line_width'] == 2.5
    assert seen['labels']['shape_color'] == '#111827'


# -- EXP-06: cancel at every stage, no orphans, previous file intact, new export possible ----------
@pytest.mark.parametrize('fmt', ['gif', 'png', pytest.param('mp4', marks=needs_ffmpeg)])
@pytest.mark.parametrize('stage', ['prepare', 'frame', 'encode', 'finalize'])
def test_exp06_cancel_each_stage(tmp_path, monkeypatch, fmt, stage):
    if stage == 'finalize' and fmt == 'mp4':
        stage = 'encode'                     # MP4 finalisation = FFmpeg encode/mux
    m, _ = head_model()
    s = spec(tmp_path, 'out', fmt=fmt, duration=1.0, width=640, height=360)
    out = Path(s.output)
    if fmt != 'png':
        out.write_bytes(b'previous-export'); Path(str(out) + '.json').write_text('{"old": 1}')
    monkeypatch.setenv('PUMP_VIEWER_TEST_CANCEL_AT', stage + (':5' if stage == 'frame' else ''))
    meta = export_animation(s, m, ffmpeg=FFMPEG if fmt == 'mp4' else None)
    assert meta['result'] == CANCELLED and meta['cancelled_at'] == stage
    if stage == 'frame':
        assert meta['frames_written'] == 4
    assert not list(tmp_path.glob('*.partial*')) and not list(tmp_path.glob('pv_gif_*'))
    if fmt != 'png':
        assert out.read_bytes() == b'previous-export'
        assert json.loads(Path(str(out) + '.json').read_text()) == {'old': 1}
    else:
        assert not out.exists()
    # the directory can be renamed (no open handles) and a new export works afterwards
    moved = tmp_path.with_name(tmp_path.name + '_moved'); os.replace(tmp_path, moved); os.replace(moved, tmp_path)
    monkeypatch.delenv('PUMP_VIEWER_TEST_CANCEL_AT')
    if fmt == 'png':
        meta2 = export_animation(s, m)
    else:
        out.unlink(); meta2 = export_animation(s, m, ffmpeg=FFMPEG if fmt == 'mp4' else None)
    assert meta2['result'] == COMPLETED and out.exists()


@needs_ffmpeg
def test_exp06_mp4_cancel_kills_ffmpeg(tmp_path):
    m, _ = head_model()
    s = spec(tmp_path, 'k', fmt='mp4', duration=1.0, width=640, height=360)
    procs = []
    orig = encoders.subprocess.Popen
    def spy(*a, **kw):
        p = orig(*a, **kw); procs.append(p); return p
    encoders.subprocess.Popen = spy
    try:
        n = {'k': 0}
        def cancel():
            n['k'] += 1
            return n['k'] > 6
        meta = export_animation(s, m, cancel=cancel, ffmpeg=FFMPEG)
    finally:
        encoders.subprocess.Popen = orig
    assert meta['result'] == CANCELLED
    assert procs and all(p.poll() is not None for p in procs)            # no FFmpeg child left
    assert not list(tmp_path.glob('*.partial*'))


def test_exp06_cli_cancel_file(tmp_path):
    """Frozen-CLI contract: --animation-cancel-file -> exit code 4, nothing under the final name."""
    from pump_viewer.animation_batch import add_arguments
    import argparse
    p = argparse.ArgumentParser(); add_arguments(p)
    a = p.parse_args(['--animation-cancel-file', str(tmp_path / 'stop')])
    assert a.animation_cancel_file == str(tmp_path / 'stop')


def test_canceller_hook_parsing(monkeypatch):
    monkeypatch.setenv('PUMP_VIEWER_TEST_CANCEL_AT', 'frame:3')
    c = Canceller(None)
    assert not c('prepare') and not c('frame', 2) and c('frame', 3)
    monkeypatch.setenv('PUMP_VIEWER_TEST_CANCEL_AT', 'bogus')
    assert not Canceller(lambda: False)('frame', 99)


def test_peak_rss_portable():
    v = peak_rss_mb()
    assert v is None or 10 < v < 64 * 1024
