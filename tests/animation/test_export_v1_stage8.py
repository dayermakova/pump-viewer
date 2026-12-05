"""V1 stage 8: animation export (MP4 / GIF / PNG sequence), mandatory tests 1-25.

Small synthetic models: a 5-step head model with non-uniform TOTIM (1, 2, 5, 10, 30 d)
and the CI PMWIN fixture (CBC, drains) for particles / drawdown.
"""
import json
import os
import shutil
import subprocess
import sys
import tracemalloc
from pathlib import Path

import numpy as np
import pytest

from pump_viewer.core import (StructuredGrid, GridTransform, BoundaryConditions, ModelDataset, ModelMetadata,
                              ArrayHeadSource, TimeAxis, TimePoint, TimeUnit)
from pump_viewer.animation import Timeline, spread_index, orbit_progress
from pump_viewer.animation.export_spec import ExportSpec, ExportError
from pump_viewer.animation import encoders, exporter
from pump_viewer.animation.exporter import export_animation, build_timeline, COMPLETED, CANCELLED, FAILED

TOTIMS = (1.0, 2.0, 5.0, 10.0, 30.0)
FFMPEG = shutil.which('ffmpeg')
needs_ffmpeg = pytest.mark.skipif(FFMPEG is None or not encoders.probe_h264(FFMPEG)[0],
                                  reason='ffmpeg with libx264 not available')


def head_model(totims=TOTIMS, shape=(2, 4, 5)):
    k, i, j = shape
    g = StructuredGrid(k, i, j, np.full(j, 10.), np.full(i, 20.), np.full((i, j), 100.),
                       np.stack([np.full((i, j), 90. - 10 * n) for n in range(k)]))
    yy, xx = np.mgrid[0:i, 0:j]
    heads = np.stack([np.stack([95. - s - 0.1 * xx - 0.05 * yy - n for n in range(k)])
                      for s in range(len(totims))]).astype(float)
    tps = tuple(TimePoint(1, s + 1, t, t, s) for s, t in enumerate(totims))
    m = ModelDataset(g, GridTransform(g), BoundaryConditions(np.ones(shape, dtype=int)),
                     ArrayHeadSource(heads.copy(), TimeAxis(tps, TimeUnit.DAYS)),
                     ModelMetadata('synthetic', 'synthetic', 'm', TimeUnit.DAYS, hdry=-1e30))
    return m, heads


def spec(tmp_path, name='a', **kw):
    d = dict(output=str(tmp_path / name), view='map', fmt='png', width=1280, height=720, fps=15, duration=1.0,
             mode='head', model_time=True, start_index=0, end_index=len(TOTIMS) - 1)
    d.update(kw)
    if d['fmt'] != 'png' and not d['output'].endswith('.' + d['fmt']):
        d['output'] += '.' + d['fmt']
    return ExportSpec(**d)


class Capture:
    """Records every set_step/set_time call the exporter makes on the scene."""
    def __init__(self, monkeypatch):
        from pump_viewer.animation import offscreen
        self.steps, self.clims, self.times = [], [], []
        orig_step, orig_time = offscreen.SceneRenderer.set_step, offscreen.SceneRenderer.set_time
        cap = self
        def set_step(scene, values, valid, totim, unit):
            cap.steps.append((float(totim), np.array(values, copy=True))); cap.clims.append(tuple(scene.clim))
            return orig_step(scene, values, valid, totim, unit)
        def set_time(scene, frame):
            cap.times.append(frame); return orig_time(scene, frame)
        monkeypatch.setattr(offscreen.SceneRenderer, 'set_step', set_step)
        monkeypatch.setattr(offscreen.SceneRenderer, 'set_time', set_time)


@pytest.fixture(scope='module')
def ci(tmp_path_factory):
    from build.make_ci_fixture import make_fixture
    from pump_viewer.ui.model import open_scenario
    project, baseline = make_fixture(tmp_path_factory.mktemp('ci'))
    pump, base, mapping = open_scenario(project, baseline)
    yield project, baseline, pump, base, mapping
    base.close(); pump.close()


# -- 1-6: frame count and model-step mapping ---------------------------------------------------
@pytest.mark.parametrize('duration,fps,n', [(12, 15, 180), (30, 24, 720), (5, 15, 75), (1.0, 30, 30), (0.5, 24, 12)])
def test_1_frame_count(duration, fps, n):
    assert ExportSpec(output='x', duration=duration, fps=fps, camera=True).n_frames == n


def test_1_2_3_4_export_mapping_nonuniform_totim(tmp_path, monkeypatch):
    m, heads = head_model()
    cap = Capture(monkeypatch)
    s = spec(tmp_path, duration=0.8, fps=15)                    # N = 12 frames, M = 5 steps
    meta = export_animation(s, m)
    assert meta['result'] == COMPLETED
    idx = [f['time_index'] for f in meta['frames']]
    assert len(idx) == 12 == len(list((tmp_path / 'a').glob('frame_*.png')))          # 1
    assert idx[0] == 0 and idx[-1] == 4                                                    # 2
    assert set(idx) == set(range(5)) and idx == sorted(idx)                               # 3 no skipped step
    assert idx == [i * 4 // 11 for i in range(12)]                                         # j_i = floor(i(M-1)/(N-1))
    # 4: mapping is uniform in *index*, never in TOTIM (no 1-2-5-10-30 d time stretching)
    assert [f['totim'] for f in meta['frames']] == [TOTIMS[j] for j in idx]
    assert meta['time']['totims'] == list(TOTIMS) and meta['time']['interpolation'] is None
    # each step is uploaded once, values exactly equal to the saved array (no Head interpolation)
    assert [t for t, _ in cap.steps] == list(TOTIMS)
    for (t, v), j in zip(cap.steps, range(5)):
        assert np.array_equal(v, heads[j])


def test_5_insufficient_duration(tmp_path):
    m, _ = head_model()
    s = spec(tmp_path, duration=0.2, fps=15)                    # 3 frames < 5 steps
    with pytest.raises(ExportError, match=r'at least 0\.333333 s|increase the duration'):
        export_animation(s, m)
    assert not (tmp_path / 'a').exists() and not (tmp_path / 'a.partial').exists()
    with pytest.raises(ValueError):
        spread_index(0, 3, 5)
    assert s.min_duration == pytest.approx(5 / 15)


def test_6_single_saved_step(tmp_path):
    m, _ = head_model(totims=(7.0,))
    s = spec(tmp_path, duration=0.4, fps=15, start_index=0, end_index=0, camera=False)
    meta = export_animation(s, m)
    assert meta['result'] == COMPLETED and {f['time_index'] for f in meta['frames']} == {0}
    assert spread_index(5, 6, 1) == 0 and spread_index(0, 1, 1) == 0


# -- 7-8: fixed colour scale, sources untouched -------------------------------------------------
def test_7_fixed_colour_scale_and_8_sources_unchanged(tmp_path, monkeypatch):
    m, heads = head_model()
    before = [m.heads.read_frame(j) for j in range(5)]
    cap = Capture(monkeypatch)
    meta = export_animation(spec(tmp_path, duration=0.4), m)
    assert len(set(cap.clims)) == 1                                       # one range for the whole video
    lo, hi = cap.clims[0]
    assert meta['color_scale']['fixed'] and (meta['color_scale']['vmin'], meta['color_scale']['vmax']) == (lo, hi)
    allv = heads[:, 0]
    assert lo <= allv.min() and hi >= allv.max()                         # covers all saved times of the layer
    for j in range(5):
        assert np.array_equal(m.heads.read_frame(j), before[j]) and np.array_equal(before[j], heads[j])           # 8: export never writes into sources


# -- 9-12: camera / particles / Timeline ---------------------------------------------------------
def test_9_camera_determinism_and_exact_end_view(tmp_path):
    m, _ = head_model()
    a = export_animation(spec(tmp_path, 'c1', view='3d', camera=True, model_time=False, duration=0.6), m)
    b = export_animation(spec(tmp_path, 'c2', view='3d', camera=True, model_time=False, duration=0.6), m)
    az_a = [f['camera_azimuth'] for f in a['frames']]; az_b = [f['camera_azimuth'] for f in b['frames']]
    assert az_a == az_b
    cam = a['camera']
    assert az_a[0] == pytest.approx(cam['start_azimuth'] % 360 if az_a[0] < 360 else cam['start_azimuth'], abs=1e-6) \
        or az_a[0] == pytest.approx(cam['start_azimuth'], abs=1e-6)
    assert (az_a[-1] - az_a[0]) == pytest.approx(cam['sweep_deg'], abs=1e-6)   # last frame = exact end view
    assert orbit_progress(8, 9) == 1.0 and orbit_progress(0, 9) == 0.0
    # ANIM-06: orbit starts at the current elevation (no 29.5° -> 35° jump)
    assert a['camera']['start']['elevation'] == pytest.approx(cam['start_elevation'], abs=1e-6)


def _png(path):
    from PIL import Image
    return np.asarray(Image.open(path).convert('RGB'))


def test_10_particle_determinism_and_12_frozen_reference(tmp_path, ci):
    project, baseline, pump, base, mapping = ci
    kw = dict(view='3d', mode='drawdown', model_time=False, particles=True, reference_index=0,
              particle_count=20, particle_layers=(1,), duration=0.4, start_index=0, end_index=0)
    a = export_animation(spec(tmp_path, 'p1', **kw), pump, base, mapping)
    b = export_animation(spec(tmp_path, 'p2', **kw), pump, base, mapping)
    assert a['result'] == b['result'] == COMPLETED, a.get('error')
    for k in range(1, 7):
        assert np.array_equal(_png(tmp_path / 'p1' / f'frame_{k:06d}.png'), _png(tmp_path / 'p2' / f'frame_{k:06d}.png'))
    p = a['particles']
    assert p['reference_totim'] == 12.0 and p['frozen_flow_field'] and p['seed'] == 0 and p['count'] == 20
    with pytest.raises(ExportError, match='reference'):
        spec(tmp_path, **{**kw, 'reference_index': None}).validate(1)


def test_11_matches_stage7_timeline(tmp_path, monkeypatch):
    m, _ = head_model()
    s = spec(tmp_path, view='3d', camera=True, duration=1.0)
    meta = export_animation(s, m)
    tl = build_timeline(s)
    assert isinstance(tl, Timeline) and tl.spread
    for f in meta['frames']:
        i = f['frame'] - 1
        assert tl.spread_index(i) == f['time_index'] == s.model_index(i)
        assert tl.state(i)['model_index'] == f['time_index']


# -- 13: incompatible modes ----------------------------------------------------------------------
def test_13_incompatible_modes(tmp_path, ci):
    project, baseline, *_ = ci
    with pytest.raises(ExportError, match='cannot be combined'):
        spec(tmp_path, particles=True, particle_mode='travel_time', reference_index=0).validate(5)
    with pytest.raises(ExportError, match='at least one animated channel'):
        spec(tmp_path, model_time=False).validate(5)
    runner = 'import sys; from pump_viewer.cli import main; sys.exit(main())'
    r = subprocess.run([sys.executable, '-c', runner, '--pmwin', str(project), '--baseline', str(baseline),
                        '--export-animation', str(tmp_path / 'x.mp4'), '--animation-model-time',
                        '--animation-particles', '--animation-particle-mode', 'estimated',
                        '--animation-reference-totim', '12', '--animation-duration', '1', '--animation-fps', '15'],
                       capture_output=True, text=True, timeout=120)
    assert r.returncode == 2 and 'cannot be combined' in r.stderr
    assert not (tmp_path / 'x.mp4').exists()


# -- 14-18: encoders -------------------------------------------------------------------------------
def _ffprobe(path):
    probe = shutil.which('ffprobe')
    r = subprocess.run([probe, '-v', 'error', '-count_frames', '-select_streams', 'v:0', '-show_entries',
                        'stream=codec_name,width,height,pix_fmt,r_frame_rate,nb_read_frames:format=duration',
                        '-of', 'json', str(path)], capture_output=True, text=True, check=True)
    return json.loads(r.stdout)


@needs_ffmpeg
def test_14_mp4_h264_frame_count(tmp_path):
    m, _ = head_model()
    s = spec(tmp_path, 'v', fmt='mp4', duration=1.0, fps=24)
    meta = export_animation(s, m)
    assert meta['result'] == COMPLETED, meta.get('error')
    st = _ffprobe(tmp_path / 'v.mp4')['streams'][0]
    assert st['codec_name'] == 'h264' and st['pix_fmt'] == 'yuv420p'
    assert (st['width'], st['height']) == (1280, 720) and st['r_frame_rate'] == '24/1'
    assert int(st['nb_read_frames']) == 24
    assert meta['encoder']['crf'] in (18, 19, 20) and not list(tmp_path.glob('*.partial*'))


def test_15_gif_frames_and_duration(tmp_path):
    from PIL import Image
    m, _ = head_model()
    meta = export_animation(spec(tmp_path, 'g', fmt='gif', duration=1.0, fps=15), m)
    assert meta['result'] == COMPLETED
    im = Image.open(tmp_path / 'g.gif')
    durs = []
    for k in range(im.n_frames):
        im.seek(k); durs.append(im.info['duration'])
    assert len(meta['frames']) == meta['encoder']['rendered_frames'] == 15
    # identical consecutive frames (map, 5 steps over 15 frames) are stored once with the summed delay
    assert im.n_frames == meta['encoder']['stored_gif_frames'] <= 15 and sum(durs) == 1000
    for n, fps in ((180, 15), (720, 24), (75, 15), (30, 30)):
        d = encoders.gif_delays_cs(n, fps)
        assert len(d) == n and sum(d) == round(100 * n / fps)          # no accumulated drift
        assert max(d) - min(d) <= 1


def test_16_png_sequence_and_23_manifest(tmp_path):
    m, _ = head_model()
    meta = export_animation(spec(tmp_path, 'seq', duration=1.0, fps=15), m)
    files = sorted(p.name for p in (tmp_path / 'seq').glob('frame_*.png'))
    assert files == [f'frame_{k:06d}.png' for k in range(1, 16)]
    assert _png(tmp_path / 'seq' / 'frame_000001.png').shape == (720, 1280, 3)
    man = json.loads((tmp_path / 'seq' / 'manifest.json').read_text())
    side = json.loads((tmp_path / 'seq.json').read_text())
    assert man == side
    for key in ('application', 'model', 'quantity', 'units', 'time', 'frames', 'color_scale', 'geometry',
                'camera', 'particles', 'video', 'encoder', 'result', 'render'):
        assert key in man, key
    assert man['application']['version'] == '0.10.0' and 'commit' in man['application']
    assert man['video'] == dict(width=1280, height=720, fps=15, duration=1.0, frame_count=15, format='png',
                                preset='custom')
    assert man['result'] == 'completed' and man['color_scale']['strategy']
    assert {'vmin', 'vmax'} <= set(man['color_scale']) and {'layer', 've', 'cutaway'} <= set(man['geometry'])


def test_17_no_ffmpeg(tmp_path, monkeypatch):
    monkeypatch.setattr(encoders, '_bundled_candidates', lambda: [])
    monkeypatch.setattr(encoders.shutil, 'which', lambda name: None)
    installed = {'/opt/homebrew/bin/ffmpeg', '/usr/local/bin/ffmpeg', '/opt/local/bin/ffmpeg'}
    is_file = Path.is_file
    monkeypatch.setattr(Path, 'is_file', lambda p, *a, **kw: False if str(p) in installed else is_file(p, *a, **kw))
    assert encoders.find_ffmpeg() == (None, 'not found')
    assert encoders.find_ffmpeg(str(tmp_path / 'nope'))[0] is None
    ok, path, source, msg = encoders.mp4_available()
    assert not ok and path is None
    m, _ = head_model()
    meta = export_animation(spec(tmp_path, 'v', fmt='mp4'), m)
    assert meta['result'] == FAILED and 'GIF or PNG' in meta['error'] and not (tmp_path / 'v.mp4').exists()
    assert export_animation(spec(tmp_path, 'seq'), m)['result'] == COMPLETED     # PNG works without FFmpeg


def test_18_encoder_error(tmp_path):
    bogus = tmp_path / 'ffmpeg'
    bogus.write_text('#!/bin/sh\necho "Unknown encoder libx264" >&2\nexit 1\n'); bogus.chmod(0o755)
    ok, _, src, msg = encoders.mp4_available(str(bogus))
    assert not ok and src == 'user' and 'libx264' in msg
    m, _ = head_model()
    meta = export_animation(spec(tmp_path, 'v', fmt='mp4', ffmpeg_path=str(bogus)), m)
    assert meta['result'] == FAILED and not (tmp_path / 'v.mp4').exists()
    # encoder dying mid-stream: sink errors, partial removed, no final file
    meta = export_animation(spec(tmp_path, 'w', fmt='mp4'), m, ffmpeg=str(bogus))
    assert meta['result'] == FAILED and not (tmp_path / 'w.mp4').exists()
    assert not list(tmp_path.glob('*.partial*'))


# -- 19-21: cancel, cleanup, memory ----------------------------------------------------------------
@pytest.mark.parametrize('fmt', ['png', 'gif', pytest.param('mp4', marks=needs_ffmpeg)])
def test_19_cancel_and_20_cleanup(tmp_path, fmt):
    m, _ = head_model()
    calls = {'n': 0}
    def cancel():
        calls['n'] += 1
        return calls['n'] > 4
    s = spec(tmp_path, 'c', fmt=fmt, duration=1.0)
    meta = export_animation(s, m, cancel=cancel)
    assert meta['result'] == CANCELLED and meta['frames_written'] == 3   # 9.6A: one check after scene preparation
    assert not Path(s.output).exists()                                   # nothing under the final name
    assert not list(tmp_path.glob('*.partial*'))                          # 20: temp files removed
    side = json.loads(Path(s.output + '.json').read_text())
    assert side['result'] == 'cancelled'


def test_21_bounded_ram(tmp_path):
    """Frames are streamed to disk: Python heap does not grow with the frame count."""
    m, _ = head_model()
    peaks = []
    for d in (0.4, 2.0):
        tracemalloc.start()
        export_animation(spec(tmp_path, f'r{d}', fmt='gif', duration=d), m)
        peaks.append(tracemalloc.get_traced_memory()[1]); tracemalloc.stop()
    frame = 1280 * 720 * 3
    assert peaks[1] < peaks[0] + 6 * frame                                # 30 vs 6 frames: no per-frame retention
    assert peaks[1] < 20 * frame


# -- 22, 24: headless CLI without Qt; GUI-independent export ---------------------------------------
def test_22_headless_cli_has_no_qt(tmp_path, ci):
    project, baseline, *_ = ci
    code = ('import sys, runpy\n'
            'sys.argv=["pump-viewer","--pmwin",%r,"--baseline",%r,"--export-animation",%r,"--animation-format","png",'
            '"--animation-view","map","--animation-camera","--animation-duration","0.2","--animation-fps","15","--mode","drawdown"]\n'
            'from pump_viewer.cli import main\n'
            'rc = main()\n'
            'bad=[m for m in sys.modules if m.split(".")[0] in ("PySide6","pyvistaqt","shiboken6")]\n'
            'print("QT", bad); sys.exit(rc or (5 if bad else 0))\n') % (str(project), str(baseline), str(tmp_path / 's'))
    env = {k: v for k, v in os.environ.items() if k != 'QT_QPA_PLATFORM'}
    r = subprocess.run([sys.executable, '-c', code], capture_output=True, text=True, timeout=180, env=env)
    assert r.returncode == 0, r.stdout + r.stderr
    assert 'QT []' in r.stdout and len(list((tmp_path / 's').glob('frame_*.png'))) == 3


def test_24_export_independent_of_gui_state(tmp_path):
    """The spec is frozen: an export reproduces exactly from its JSON alone."""
    m, _ = head_model()
    s = spec(tmp_path, 'f1', view='3d', camera=True, ve=7.0, cutaway=False, duration=0.4,
             camera_start=((300., -200., 400.), (25., 40., 60.), (0., 0., 1.)))
    with pytest.raises(Exception):
        s.ve = 1.0                                                           # frozen dataclass
    again = ExportSpec.from_dict(json.loads(s.to_json()))
    assert again == s
    a = export_animation(s, m)
    b = export_animation(again.__class__(**{**again.__dict__, 'output': str(tmp_path / 'f2')}), m)
    assert a['geometry'] == b['geometry'] and a['geometry']['ve'] == 7.0 and not a['geometry']['cutaway']
    for k in (1, 6):
        assert np.array_equal(_png(tmp_path / 'f1' / f'frame_{k:06d}.png'), _png(tmp_path / 'f2' / f'frame_{k:06d}.png'))
