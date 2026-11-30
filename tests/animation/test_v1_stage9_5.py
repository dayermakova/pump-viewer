"""V1 stage 9.5: unified export template, final hold, orbit duration, preview, disk space (18 tests)."""
import json
import os
import shutil
from pathlib import Path

import numpy as np
import pytest

from pump_viewer.animation.export_spec import ExportSpec, ExportError, HOLDS
from pump_viewer.animation import exporter, encoders, style as vs
from pump_viewer.animation.camera import orbit_progress
from pump_viewer.animation.exporter import export_animation, COMPLETED, CANCELLED, FAILED, DiskSpaceError
from tests.animation.test_export_v1_stage8 import head_model, spec, Capture, _png

T180 = tuple(float(t) for t in range(1, 181))


def combined(tmp_path, **kw):
    d = dict(output=str(tmp_path / 'c.mp4'), view='combined', fmt='mp4', width=1920, height=1080, fps=24,
             duration=30.0, mode='head', model_time=True, start_index=0, end_index=179, camera=True,
             final_hold=1.0)
    d.update(kw)
    return ExportSpec(**d)


# -- 1-4: 720 frames, 30 s, all 180 TOTIMs, hold ---------------------------------------------------
def test_1_720_frames_2_exact_30s():
    s = combined(Path('/nonexistent'))
    s.validate(180)
    assert s.n_frames == 720 and s.n_frames / s.fps == 30.0


def test_3_all_180_totims_4_hold_keeps_every_step():
    s = combined(Path('/nonexistent'))
    idx = [s.model_index(i) for i in range(s.n_frames)]
    assert sorted(set(idx)) == list(range(180)) and idx == sorted(idx)
    assert s.hold_frames == 24 and idx[-24:] == [179] * 24 and idx[-25] == 179 or idx[-25] <= 179
    assert idx.index(179) <= 720 - 24
    for h in HOLDS:
        t = combined(Path('/x'), final_hold=h); t.validate(180)
        assert sorted(set(t.model_index(i) for i in range(720))) == list(range(180))
    with pytest.raises(ExportError, match='hold'):
        combined(Path('/x'), duration=7.5, final_hold=2.0).validate(180)      # 180 frames - 48 < 180 steps
    with pytest.raises(ExportError):
        combined(Path('/x'), final_hold=0.5).validate(180)
    # presentation preset applies the 1 s hold only when every step still fits
    assert combined(Path('/x'), final_hold=0.0).with_preset().final_hold == 1.0
    assert combined(Path('/x'), duration=7.5, final_hold=0.0).with_preset().final_hold == 0.0


def test_5_fixed_colour_scale_with_hold(tmp_path, monkeypatch):
    m, _ = head_model()
    cap = Capture(monkeypatch)
    meta = export_animation(spec(tmp_path, 'h', duration=2.0, fps=15, final_hold=1.0), m)
    assert meta['result'] == COMPLETED
    assert len(set(cap.clims)) == 1 and meta['time']['final_hold_frames'] == 15
    assert [f['time_index'] for f in meta['frames']][-15:] == [4] * 15
    assert sorted({f['time_index'] for f in meta['frames']}) == [0, 1, 2, 3, 4]


# -- 6-7: camera end view, independent orbit duration ---------------------------------------------
@pytest.mark.parametrize('video,orbit,expect', [(2.0, 2.0, 'end_on_last'), (2.0, 1.0, 'stays_at_end'),
                                                (1.0, 2.0, 'error'), (1.0, None, 'static')])
def test_6_end_view_and_7_orbit_duration(tmp_path, video, orbit, expect):
    m, _ = head_model()
    kw = dict(view='3d', duration=video, fps=15, width=1280, height=720)
    if expect == 'static':
        kw.update(camera=False)
    else:
        kw.update(camera=True, orbit_duration=orbit, orbit_angle=60.0)
    s = spec(tmp_path, f'o{video}_{orbit}', **kw)
    if expect == 'error':
        with pytest.raises(ExportError, match='orbit duration'):
            s.validate(5)
        return
    meta = export_animation(s, m)
    assert meta['result'] == COMPLETED, meta.get('error')
    az = [f['camera_azimuth'] for f in meta['frames']]
    if expect == 'static':
        assert len(set(az)) == 1
        return
    of = s.orbit_frames
    assert orbit_progress(of - 1, of) == 1.0 and orbit_progress(10 ** 6, of) == 1.0
    assert abs(abs(az[of - 1] - az[0]) - 60.0) < 1e-6                     # exact end view
    assert len(set(az[of - 1:])) == 1                                     # camera stays at the end
    if expect == 'end_on_last':
        assert of == len(az)


# -- 8-10: determinism, style preset, layers/labels -------------------------------------------------
def test_8_deterministic_reexport(tmp_path):
    m, _ = head_model()
    a = export_animation(spec(tmp_path, 'd1', duration=0.4, fps=15, view='3d', camera=True), m)
    b = export_animation(spec(tmp_path, 'd2', duration=0.4, fps=15, view='3d', camera=True), m)
    assert a['result'] == b['result'] == COMPLETED
    for f in sorted((tmp_path / 'd1').glob('frame_*.png')):
        assert np.array_equal(_png(f), _png(tmp_path / 'd2' / f.name))


def test_9_style_matches_preset_and_10_layers_labels():
    s = combined(Path('/x'), final_hold=0.0, particles=True, particle_layers=(0, 2)).with_preset()
    st = vs.STYLES[s.particle_style]
    assert s.particle_style == 'presentation' and s.max_pathlines == st.max_lines == 32
    assert s.pathline_opacity == st.line_opacity and s.particle_size == st.particle_px_1080
    assert s.trail_seconds == st.trail_seconds and s.particle_count == st.particle_count
    d = ExportSpec.from_dict(json.loads(s.to_json()))
    assert d == s                                                           # frozen ExportSpec round-trips
    assert vs.layer_color(0) != vs.layer_color(2) and vs.geometry_color(0) != vs.geometry_color(2)


def test_10b_labels_in_metadata(tmp_path):
    from tests.animation.test_export_v1_stage8 import ci as _ci  # noqa: F401  (fixture module import)
    m, _ = head_model()
    meta = export_animation(spec(tmp_path, 'g', duration=0.4, fps=15, view='combined', color_mode='geometry',
                                 block_opacity=0.35), m)
    assert meta['result'] == COMPLETED, meta.get('error')
    g = meta['geometry']
    assert g['color_mode'] == 'geometry' and g['template'] and 'depth_peeling_used' in g


# -- 11-13: GIF decode + delay, PNG manifest ------------------------------------------------------------
def test_11_gif_decodes_12_total_delay(tmp_path):
    from PIL import Image
    m, _ = head_model()
    meta = export_animation(spec(tmp_path, 'p', fmt='gif', duration=1.0, fps=15, final_hold=0.0), m)
    im = Image.open(tmp_path / 'p.gif'); total = 0
    for k in range(im.n_frames):
        im.seek(k); im.convert('RGB').load(); total += im.info['duration']
    assert meta['result'] == COMPLETED and total == 1000
    assert sum(encoders.gif_delays_cs(75, 15)) == 500                    # 5 s preview: 75 frames at 15 fps


def test_13_png_manifest_matches_files(tmp_path):
    m, _ = head_model()
    meta = export_animation(spec(tmp_path, 'seq', duration=1.0, fps=15), m)
    man = json.loads((tmp_path / 'seq' / 'manifest.json').read_text())
    files = sorted(p.name for p in (tmp_path / 'seq').glob('frame_*.png'))
    assert len(files) == man['video']['frame_count'] == len(man['frames']) == 15
    assert [f['frame'] for f in man['frames']] == list(range(1, 16))


# -- 14-16: cancel, existing file kept, disk shortage --------------------------------------------------
def test_14_cancel_leaves_no_orphans_15_existing_kept(tmp_path):
    m, _ = head_model()
    old = tmp_path / 'k.gif'; old.write_bytes(b'GIF89a-previous'); (tmp_path / 'k.gif.json').write_text('{"old": 1}')
    n = {'k': 0}
    def cancel():
        n['k'] += 1
        return n['k'] > 3
    meta = export_animation(spec(tmp_path, 'k', fmt='gif', duration=1.0), m, cancel=cancel)
    assert meta['result'] == CANCELLED
    assert old.read_bytes() == b'GIF89a-previous' and json.loads((tmp_path / 'k.gif.json').read_text()) == {'old': 1}
    assert not list(tmp_path.glob('*.partial*'))
    # an encoder failure also keeps the previous file
    bogus = tmp_path / 'ffmpeg'; bogus.write_text('#!/bin/sh\nexit 1\n'); bogus.chmod(0o755)
    oldm = tmp_path / 'v.mp4'; oldm.write_bytes(b'old-mp4')
    meta = export_animation(spec(tmp_path, 'v', fmt='mp4'), m, ffmpeg=str(bogus))
    assert meta['result'] == FAILED and oldm.read_bytes() == b'old-mp4'
    # PNG re-export onto an existing sequence is refused; the old frames and manifest stay untouched
    assert export_animation(spec(tmp_path, 'r', duration=0.4, fps=15), m)['result'] == COMPLETED
    snap = {p.name: p.read_bytes() for p in (tmp_path / 'r').iterdir()}
    meta = export_animation(spec(tmp_path, 'r', duration=0.4, fps=15), m)
    assert meta['result'] == FAILED and 'already exists' in meta['error']
    assert {p.name: p.read_bytes() for p in (tmp_path / 'r').iterdir()} == snap
    assert not list(tmp_path.glob('*.partial*'))


def test_16_disk_shortage_monkeypatched(tmp_path):
    m, _ = head_model()
    before = sorted(p.name for p in tmp_path.iterdir())
    s = spec(tmp_path, 'full', fmt='gif', duration=1.0)
    with pytest.raises(DiskSpaceError, match='need about .* available'):
        exporter.check_disk_space(s, probe_rgb=np.zeros((720, 1280, 3), np.uint8), free=lambda p: 1024)
    orig = exporter.free_bytes
    try:
        exporter.free_bytes = lambda p: 1024
        meta = export_animation(s, m)
    finally:
        exporter.free_bytes = orig
    assert meta['result'] == FAILED and meta['disk_refused'] and 'Not enough disk space' in meta['error']
    assert sorted(p.name for p in tmp_path.iterdir()) == before             # nothing at all written
    info = exporter.check_disk_space(s, probe_rgb=np.zeros((720, 1280, 3), np.uint8))
    assert info['need_bytes'] > 0 and info['free_bytes'] > info['need_bytes']


def test_16b_real_full_disk_optional(tmp_path):
    """Optional real-volume check; opt in with a dedicated scratch directory."""
    value = os.environ.get("PV_TEST_FULL_DISK_DIR")
    if not value:
        pytest.skip("PV_TEST_FULL_DISK_DIR not configured")
    volume = Path(value).expanduser().resolve()
    if not volume.is_dir() or shutil.disk_usage(volume).free > 30 * 2 ** 20:
        pytest.skip("Configured scratch volume is not nearly full")
    m, _ = head_model()
    target = volume / 'PV1_disk_check_should_not_exist.mp4'
    assert not target.exists()
    listing = sorted(os.listdir(volume)); mtime = volume.stat().st_mtime_ns
    s = ExportSpec(output=str(target), view='map', fmt='mp4', width=1920, height=1080, fps=24, duration=30.0,
                   mode='head', model_time=True, start_index=0, end_index=4)
    meta = export_animation(s, m, ffmpeg=shutil.which('ffmpeg') or '/bin/false')
    assert meta['result'] == FAILED and meta.get('disk_refused'), meta.get('error')
    assert 'available' in meta['error'] and not target.exists()
    assert sorted(os.listdir(volume)) == listing and volume.stat().st_mtime_ns == mtime


# -- 17: GIF/PNG without FFmpeg --------------------------------------------------------------------------
def test_17_gif_png_without_ffmpeg(tmp_path, monkeypatch):
    monkeypatch.setattr(encoders, '_bundled_candidates', lambda: [])
    monkeypatch.setattr(encoders.shutil, 'which', lambda name: None)
    m, _ = head_model()
    assert export_animation(spec(tmp_path, 'g', fmt='gif', duration=0.4), m)['result'] == COMPLETED
    assert export_animation(spec(tmp_path, 's', duration=0.4), m)['result'] == COMPLETED
    files = exporter.export_preview(spec(tmp_path, 'pv', fmt='gif', duration=1.0), m)
    assert [Path(f).name for f in files] == ['pv_preview_start.png', 'pv_preview_middle.png', 'pv_preview_end.png']
