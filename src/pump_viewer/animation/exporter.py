"""Deterministic animation export (V1 stage 8): one pipeline for GUI worker and headless CLI.

frame i -> animation time t_i = i / FPS -> (saved step j_i, camera pose, particle state)
-> off-screen render -> encoder. N = round(D·FPS) frames are always produced, however
long each frame takes. Saved steps are shown as stored (no interpolation, no skipping),
the colour scale is fixed before the first frame, pathlines are traced once.
"""
from __future__ import annotations
from dataclasses import replace
from pathlib import Path
import json
import os
import subprocess
import sys
import time
try:                                  # POSIX only; Windows has no `resource` module (RC: frozen Windows build)
    import resource
except ImportError:                   # pragma: no cover - exercised on Windows CI
    resource = None

import numpy as np

from pump_viewer import __version__
from .export_spec import ExportSpec, ExportError
from .encoders import make_sink, mp4_available, EncoderError
from .timeline import Timeline, spread_index
from . import style as _vs

COMPLETED, CANCELLED, FAILED = 'completed', 'cancelled', 'failed'
CANCEL_STAGES = ('prepare', 'frame', 'encode', 'finalize')


class ExportCancelled(Exception):
    """Raised at a cancellation check point. An Exception (not KeyboardInterrupt), so libraries such as
    Pillow close and remove their half-written files before it propagates (Windows file handles)."""


def peak_rss_mb():
    """Peak resident memory of this process in MB on Linux, macOS and Windows (None if unknown)."""
    try:
        if resource is not None:
            r = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
            return round(r / 2 ** 20 if sys.platform == 'darwin' else r / 1024, 1)   # macOS reports bytes
        import ctypes
        from ctypes import wintypes
        class PMC(ctypes.Structure):
            _fields_ = [('cb', wintypes.DWORD), ('PageFaultCount', wintypes.DWORD),
                        ('PeakWorkingSetSize', ctypes.c_size_t), ('WorkingSetSize', ctypes.c_size_t),
                        ('QuotaPeakPagedPoolUsage', ctypes.c_size_t), ('QuotaPagedPoolUsage', ctypes.c_size_t),
                        ('QuotaPeakNonPagedPoolUsage', ctypes.c_size_t),
                        ('QuotaNonPagedPoolUsage', ctypes.c_size_t), ('PagefileUsage', ctypes.c_size_t),
                        ('PeakPagefileUsage', ctypes.c_size_t)]
        c = PMC(); c.cb = ctypes.sizeof(PMC)
        h = ctypes.windll.kernel32.GetCurrentProcess()
        if ctypes.windll.psapi.GetProcessMemoryInfo(h, ctypes.byref(c), c.cb):
            return round(c.PeakWorkingSetSize / 2 ** 20, 1)
    except Exception:
        pass
    return None


class Canceller:
    """EXP-06: one cancellation check used at every stage (prepare, frame, encode, finalize).

    `cancel` is the caller's no-argument flag (GUI worker, CLI signal / cancel file). For deterministic
    platform smoke tests the environment variable PUMP_VIEWER_TEST_CANCEL_AT=<stage>[:<frame>] cancels at
    that stage (documented test hook; it only ever stops an export)."""
    def __init__(self, cancel=None):
        self.cancel = cancel
        self.stage = None
        hook = os.environ.get('PUMP_VIEWER_TEST_CANCEL_AT', '').strip()
        stage, _, n = hook.partition(':')
        self.hook = (stage, int(n) if n.isdigit() else None) if stage in CANCEL_STAGES else None

    def __call__(self, stage='frame', frame=None):
        self.stage = stage
        if self.hook and self.hook[0] == stage and (self.hook[1] is None or frame is None or frame >= self.hook[1]):
            return True
        return bool(self.cancel is not None and self.cancel())

    def check(self, stage='frame', frame=None):
        if self(stage, frame):
            raise ExportCancelled(stage)


def git_commit():
    try:
        root = Path(__file__).resolve().parents[3]
        r = subprocess.run(['git', '-C', str(root), 'rev-parse', '--short', 'HEAD'], capture_output=True,
                           text=True, timeout=5)
        return r.stdout.strip() or None if r.returncode == 0 else None
    except Exception:
        return None


def _unit(pump):
    u = str(pump.heads.time_axis.unit.value)
    return 'days' if u in ('days', 'day', 'd') else u


def model_name(pump):
    """Project name: PMWIN/NAM stem when the folder name is generic."""
    from pump_viewer.ui.offscreen_export import _display_name
    name = _display_name(pump)
    stems = set()
    for f in pump.metadata.source_files:
        folder = Path(f).parent
        if folder.is_dir():
            stems.update(p.stem for p in folder.glob('*.nam') if p.is_file())
    return next(iter(stems)) if len(stems) == 1 else name


def fixed_color_range(pump, base, mapping, spec):
    """Fixed range over ALL saved times (never recomputed per frame)."""
    from pump_viewer.ui.offscreen_export import _safe_range
    if spec.clim is not None:
        return tuple(map(float, spec.clim)), spec.scale_strategy
    if spec.mode == 'drawdown':
        from pump_viewer.ui.drawdown_scale import scan_drawdown_ranges, choose_drawdown_range
        ranges = scan_drawdown_ranges(pump, base, mapping)
        # Same default as the GUI ("3D colors: Match map"): layer range over all saved times.
        return _safe_range(choose_drawdown_range(ranges, mode='layer', layer_index=spec.layer)), \
            f'L{spec.layer + 1} range over all saved times' + _scope_note(spec)
    from pump_viewer.ui.head_scale import scan_head_ranges
    r = scan_head_ranges(pump)
    return _safe_range(r[spec.layer]), f'L{spec.layer + 1} range over all saved times' + _scope_note(spec)


def _scope_note(spec):
    """RC-04: say which view the quantitative scale belongs to."""
    if spec.view == 'map':
        return '; applies to the map'
    if getattr(spec, 'color_mode', 'field') == 'geometry':
        return ('; applies to the map only -- 3D block in Layer geometry mode '
                '(colour = layer number, no quantitative scale)')
    return '; applies to the map and the 3D block (3D matches map)'


def trace_reference(pump, spec):
    """Stage J pathlines at the explicit frozen reference step (traced once)."""
    from pump_viewer.io.budget import BudgetProject
    from pump_viewer.analysis.particles import calculate_scenarios
    from pump_viewer.ui.particle_batch import resolve_porosity
    project = BudgetProject.from_dataset(pump)
    porosity, origin = resolve_porosity(pump, spec.porosity)
    res = calculate_scenarios(pump, project, spec.reference_index, layers=tuple(spec.particle_layers),
                              direction='backward', seed_rule='drains', porosity=porosity)[0]
    res.metadata['porosity_origin'] = origin
    res.metadata['cbc_path'] = str(project.cbc.path) if project.cbc is not None else None
    try:                                   # EXP-02: DRN (seed cells) / HFB (barriers) actually used
        from pump_viewer.analysis.section_features import load_features
        res.metadata['feature_sources'] = list(load_features(pump).sources)
    except Exception:
        res.metadata['feature_sources'] = []
    res.metadata['porosity_value'] = (float(porosity) if np.ndim(porosity) == 0 else
                                      dict(kind='spatial field', min=float(np.nanmin(porosity)),
                                           max=float(np.nanmax(porosity))))
    return res


def source_list(pump, base=None, spec=None, result=None, baseline_path=None):
    """Every input file the export depends on, with its role (EXP-02)."""
    out, seen = [], set()

    def add(path, role):
        if path is None:
            return
        key = str(Path(path).absolute())
        if key in seen:
            return
        seen.add(key)
        out.append(dict(path=str(path), role=role))
    names = {'discret.dat': 'grid / layer elevations (PMWIN DIS)', 'bas.dat': 'IBOUND / HNOFLO (PMWIN BAS)',
             'heads.dat': 'heads (binary MODFLOW output)'}
    roles = {'.dis': 'grid (DIS)', '.bas': 'IBOUND (BAS)', '.hds': 'heads (binary MODFLOW output)',
             '.npz': 'heads (NPZ)'}
    for f in pump.metadata.source_files:
        add(f, names.get(Path(f).name.lower()) or roles.get(Path(f).suffix.lower(), 'model file'))
    folders = {Path(f).parent for f in pump.metadata.source_files}
    for folder in sorted(folders):
        if folder.is_dir():
            for nam in sorted(folder.glob('*.nam')):
                add(nam, 'name file (NAM)')
    if spec is not None and spec.mode == 'drawdown':
        bp = baseline_path or (base.metadata.source_files[0] if base is not None and base.metadata.source_files else None)
        if base is not None and base.metadata.geometry_provenance.get('reference_token'):
            out.append(dict(path=None, role=base.metadata.geometry_provenance['reference_label']))
        else:
            add(bp, 'baseline heads (user-supplied reference, Δh = baseline − head)' if bp else None)
        if bp is None:
            out.append(dict(path=None, role='baseline: path unknown to the exporter'))
    elif baseline_path and not str(baseline_path).startswith('@'):
        add(baseline_path, 'baseline heads (loaded, not used by this export)')
    cbc = result.metadata.get('cbc_path') if result is not None else None
    if cbc:
        add(cbc, 'cell-by-cell budget (CBC): pathline velocities and DRAIN seed cells')
    else:
        for folder in sorted(folders):
            if folder.is_dir():
                for c in sorted(p for p in folder.iterdir() if p.is_file() and (
                        p.name.lower() == 'budget.dat' or p.suffix.lower() in ('.cbc', '.bud', '.cbb'))):
                    add(c, 'cell-by-cell budget (CBC): present, not used by this export')
    if result is not None:
        for f in result.metadata.get('feature_sources') or ():
            name = Path(f).name.lower()
            add(f, 'DRN package: drain seed cells' if 'drn' in name else
                'HFB package: impermeable barriers (pathline stop / crossing check)' if 'hfb' in name else
                'boundary feature file')
        por = result.metadata.get('porosity_origin')
        out.append(dict(path=None, role=f'effective porosity for pathlines: {por}',
                        value=result.metadata.get('porosity_value')))
    return out


def frame_values(pump, base, mapping, index, mode):
    from pump_viewer.ui.model import compute_bundle
    b = compute_bundle(pump, base, mapping, index, 0, 0)
    if mode == 'drawdown':
        if b.drawdown is None:
            raise ExportError('Drawdown needs a baseline')
        return np.asarray(np.ma.getdata(b.drawdown), float), ~np.ma.getmaskarray(b.drawdown), b.totim
    return np.asarray(b.heads, float), np.asarray(b.valid_mask, bool), b.totim


def build_timeline(spec, anim=None, orbit=None):
    """Stage 7 Timeline for the export: same particle and camera functions as the GUI."""
    from .camera import orbit_pose, orbit_progress
    tl = Timeline(duration=(spec.n_frames - 1) / spec.fps, fps=spec.fps,
                  model_steps=spec.n_steps if spec.model_time else None, spread=spec.model_time)
    if anim is not None:
        tl.channels['particles'] = lambda t: anim.positions(t)[0]
    if orbit is not None and spec.camera:
        tl.channels['camera'] = lambda t: orbit_pose(orbit, orbit_progress(round(t * spec.fps), spec.orbit_frames)
                                                     * orbit.duration)[0]
    return tl


def export_animation(spec: ExportSpec, pump, base=None, mapping=None, *, result=None, progress=None,
                     cancel=None, ffmpeg=None, baseline_path=None):
    """Run one export. Returns the metadata dict (also written to `<output>.json`)."""
    from .offscreen import SceneRenderer
    t0 = time.perf_counter()
    spec.validate(len(pump.heads.time_axis))
    unit = _unit(pump)
    meta = dict(application=dict(name='Pump Viewer', version=__version__, commit=git_commit()),
                model=dict(name=model_name(pump), source_files=[str(f) for f in pump.metadata.source_files],
                           grid=list(pump.grid.shape)),
                quantity='Drawdown' if spec.mode == 'drawdown' else 'Head',
                units=dict(value='m', time=unit, length=str(pump.metadata.length_unit)),
                spec=spec.to_dict(), result=FAILED)
    out = Path(spec.output)
    sink = None
    scene = None
    frames = []
    cx = Canceller(cancel)
    try:
        if spec.fmt == 'mp4':
            ok, path, source, msg = mp4_available(spec.ffmpeg_path) if ffmpeg is None else (True, ffmpeg, 'given', '')
            if not ok:
                raise EncoderError(f'MP4 disabled: {msg}. Choose GIF or PNG sequence.')
            ffmpeg = path
            meta['ffmpeg_source'] = source
        clim, strategy = fixed_color_range(pump, base, mapping, spec)
        spec_c = spec if spec.clim else replace(spec, clim=clim, scale_strategy=strategy)
        labels = dict(model=meta['model']['name'], unit=unit)
        if spec.mode=='drawdown' and base is not None:
            from pump_viewer.ui.model import reference_label, reference_short
            meta['reference']=reference_label(base)
            labels['reference']='vs '+reference_short(base)
        paths = ()
        if spec.particles:
            result = result or trace_reference(pump, spec)
            paths = [p for p in result.paths if len(p.points) > 1]
            labels.update(path_counts=_vs.pathline_counts(result.paths, spec.display_layers))
            labels.update(reference_totim=float(result.metadata['totim']), paths_total=len(result.paths),
                          porosity=result.metadata.get('porosity_origin') or result.metadata.get('porosity_label')
                          or str(result.metadata.get('porosity')))
        scene = SceneRenderer(pump, spec_c, clim=clim, paths=paths, labels=labels)
        tl = build_timeline(spec_c, scene.anim, getattr(scene, 'orbit', None))
        cx.check('prepare')                      # EXP-06: scene preparation done, nothing written yet
        meta['disk'] = check_disk_space(spec_c, scene, pump, base, mapping, unit)   # before any output file
        sink = make_sink(spec_c, ffmpeg)
        n = spec_c.n_frames
        cam0 = None
        current = spec_c.model_index(0)          # uploaded by the disk-space probe
        for i in range(n):
            cx.check('frame', i + 1)
            j = spec_c.model_index(i)
            if j != current:
                values, valid, totim = frame_values(pump, base, mapping, j, spec_c.mode)
                scene.set_step(values, valid, totim, unit)
                del values, valid
                current = j
            scene.set_time(i)
            sink.write(scene.image())
            rec = dict(frame=i + 1, time_s=round(i / spec_c.fps, 6), time_index=int(j),
                       totim=float(pump.heads.time_axis.by_index(j).totim))
            if '3d' in scene.views:
                rec['camera_azimuth'] = round(scene.camera_state['azimuth'], 6)
                cam0 = cam0 or dict(scene.camera_state)
            frames.append(rec)
            if progress is not None:
                el = time.perf_counter() - t0
                progress(dict(frame=i + 1, n=n, totim=rec['totim'], elapsed=el,
                              eta=el / (i + 1) * (n - i - 1), stage='Rendering frame'))
            active = n - spec_c.hold_frames
            if spec_c.model_time and i < active and spec_c.start_index + spread_index(i, active, spec_c.n_steps) != j:
                raise AssertionError('export step mapping differs from the Stage 7 Timeline')
        if progress is not None:
            progress(dict(frame=n, n=n, totim=frames[-1]['totim'], elapsed=time.perf_counter() - t0, eta=0.0,
                          stage='Encoding'))
        enc = sink.info()
        cx.check('encode')
        final = sink.finish(cancel=cx)
        meta.update(result=COMPLETED, output=str(final))
        meta['encoder'] = {**enc, **sink.info()}
        _fill(meta, spec_c, clim, strategy, frames, cam0, scene, result, unit)
        meta['model']['sources'] = source_list(pump, base, spec, result if spec.particles else None, baseline_path)
        scene.close(); scene = None
    except (ExportCancelled, KeyboardInterrupt) as exc:
        if sink is not None:
            sink.abort()
        meta.update(result=CANCELLED, frames_written=len(frames),
                    cancelled_at=str(exc) if isinstance(exc, ExportCancelled) else cx.stage)
    except Exception as exc:
        if sink is not None:
            sink.abort()
        meta.update(result=FAILED, error=f'{type(exc).__name__}: {exc}')
        if isinstance(exc, DiskSpaceError):
            meta['disk_refused'] = True
    finally:
        if scene is not None:
            scene.close()
    meta['render'] = dict(seconds=round(time.perf_counter() - t0, 2),
                          peak_rss_mb=peak_rss_mb())
    meta_path = Path(str(out) + '.json') if spec.fmt != 'png' or meta['result'] != COMPLETED else out / 'manifest.json'
    if meta['result'] != COMPLETED and out.exists() and meta_path.exists():
        # an earlier successful export lives under this name: keep its sidecar consistent
        meta_path = Path(str(out) + '.failed.json')
    text = json.dumps(meta, indent=1, ensure_ascii=False, default=_jsonable)
    if meta.get('disk_refused'):
        meta['metadata_path'] = None             # full target disk: write nothing at all
        return meta
    try:
        meta_path.parent.mkdir(parents=True, exist_ok=True)
        meta_path.write_text(text, encoding='utf-8')
        if spec.fmt == 'png' and meta['result'] == COMPLETED:
            Path(str(out) + '.json').write_text(text, encoding='utf-8')
    except OSError as exc:                       # e.g. disk full: report, never crash the caller
        meta['metadata_write_error'] = f'{type(exc).__name__}: {exc}'
    return meta


class DiskSpaceError(ExportError):
    """Refused before any file was created: nothing (not even the JSON sidecar) is written."""


DISK_MARGIN = 1.25
TMP_MIN_FREE = 64 * 2 ** 20


def estimate_bytes(spec, probe_rgb):
    """Conservative size of the finished output from one rendered probe frame (+25 % margin)."""
    import io
    from PIL import Image
    n = spec.n_frames
    img = Image.fromarray(np.asarray(probe_rgb, dtype=np.uint8))
    buf = io.BytesIO()
    if spec.fmt == 'png':
        img.save(buf, format='PNG', compress_level=3)
        per = buf.tell()
    elif spec.fmt == 'gif':
        img.quantize(colors=256).save(buf, format='GIF')
        per = buf.tell()
    else:                                        # H.264 CRF ~19: bounded by 0.15 bit / pixel / frame
        per = spec.width * spec.height * 0.15 / 8
    return int(per * n * DISK_MARGIN) + 2 ** 20


def free_bytes(path):
    import shutil
    p = Path(path)
    while not p.exists() and p != p.parent:
        p = p.parent
    return shutil.disk_usage(p).free


def check_disk_space(spec, scene=None, pump=None, base=None, mapping=None, unit='', *, probe_rgb=None,
                     free=None):
    """EXP-08 / 6.4: refuse an export that cannot fit BEFORE any output or temp file is created."""
    import tempfile
    free = free or free_bytes
    if probe_rgb is None:
        j = spec.model_index(0)
        values, valid, totim = frame_values(pump, base, mapping, j, spec.mode)
        scene.set_step(values, valid, totim, unit)       # frame 0 step; the loop reuses it (no re-upload)
        probe_rgb = scene.image()
    need = estimate_bytes(spec, probe_rgb)
    target = Path(spec.output).absolute().parent
    have = free(target)
    tmp = tempfile.gettempdir()
    have_tmp = free(tmp)
    info = dict(target=str(target), need_bytes=need, free_bytes=int(have), tmp=tmp, tmp_free_bytes=int(have_tmp),
                margin=DISK_MARGIN)
    if have < need:
        raise DiskSpaceError(f'Not enough disk space for the {spec.fmt.upper()} export in {target}: need about '
                          f'{need / 2 ** 20:,.1f} MB (estimate incl. 25 % margin), available {have / 2 ** 20:,.1f} MB. '
                          f'Nothing was written; existing files are unchanged.')
    if have_tmp < TMP_MIN_FREE:
        raise DiskSpaceError(f'Not enough space in the temporary directory {tmp}: available '
                          f'{have_tmp / 2 ** 20:,.1f} MB, need at least {TMP_MIN_FREE / 2 ** 20:.0f} MB.')
    return info


def export_preview(spec, pump, base=None, mapping=None, *, result=None, baseline_path=None, out_dir=None):
    """EXP-09: start / middle / end control frames (PNG) with the exact export template."""
    from PIL import Image
    from .offscreen import SceneRenderer
    spec.validate(len(pump.heads.time_axis))
    unit = _unit(pump)
    clim, strategy = fixed_color_range(pump, base, mapping, spec)
    spec_c = spec if spec.clim else replace(spec, clim=clim, scale_strategy=strategy)
    labels = dict(model=model_name(pump), unit=unit)
    if spec.mode=='drawdown' and base is not None:
        from pump_viewer.ui.model import reference_short
        labels['reference']='vs '+reference_short(base)
    paths = ()
    if spec.particles:
        result = result or trace_reference(pump, spec)
        paths = [p for p in result.paths if len(p.points) > 1]
        labels.update(path_counts=_vs.pathline_counts(result.paths, spec.display_layers))   # RC-03
        labels.update(reference_totim=float(result.metadata['totim']), paths_total=len(result.paths),
                      porosity=result.metadata.get('porosity_origin') or str(result.metadata.get('porosity')))
    scene = SceneRenderer(pump, spec_c, clim=clim, paths=paths, labels=labels)
    out = Path(spec.output)
    folder = Path(out_dir) if out_dir else out.parent
    folder.mkdir(parents=True, exist_ok=True)
    stem = out.stem if out.suffix else out.name
    files = []
    try:
        n = spec_c.n_frames
        for tag, i in (('start', 0), ('middle', (n - 1) // 2), ('end', n - 1)):
            j = spec_c.model_index(i)
            values, valid, totim = frame_values(pump, base, mapping, j, spec_c.mode)
            scene.set_step(values, valid, totim, unit); scene.set_time(i)
            f = folder / f'{stem}_preview_{tag}.png'
            Image.fromarray(scene.image()).save(f)
            files.append(str(f))
    finally:
        scene.close()
    return files


def _jsonable(o):
    if isinstance(o, np.generic):
        return o.item()
    if isinstance(o, np.ndarray):
        return o.tolist()
    return str(o)


def _fill(meta, spec, clim, strategy, frames, cam0, scene, result, unit):
    sel = sorted({f['time_index'] for f in frames})
    meta['time'] = dict(model_time=spec.model_time, start_index=spec.start_index, end_index=spec.end_index,
                        selected_steps=len(sel), totims=[f['totim'] for f in frames if f['frame'] == 1 or
                                                         frames[f['frame'] - 2]['time_index'] != f['time_index']],
                        mapping='j_i = floor(i (M-1) / (N-1))' if spec.model_time else 'fixed step',
                        interpolation=None)
    meta['frames'] = frames
    geo = spec.view != 'map' and getattr(spec, 'color_mode', 'field') == 'geometry'
    if strategy and 'applies to' not in strategy:        # e.g. a frozen 9.5 spec: replace the old wording
        strategy = strategy.replace('; 3D matches map', '') + _scope_note(spec)
    meta['color_scale'] = dict(vmin=clim[0], vmax=clim[1], strategy=strategy, fixed=True, cmap='viridis',
                               invalid='lightgray',
                               applies_to=('map' if spec.view == 'map' or geo else 'map + 3D block'),
                               block_3d=('Layer geometry: colour = layer number (not a quantitative scale)'
                                         if geo else ('quantitative, same scale as the map'
                                                      if spec.view != 'map' else None)))
    meta['geometry'] = dict(view=spec.view, layer=spec.layer + 1, all_layers=spec.all_layers, ve=spec.ve,
                            cutaway=spec.cutaway, block_opacity=spec.block_opacity,
                            map_layer=f'L{spec.layer + 1} (colour field)', color_mode=spec.color_mode,
                            layer_visible=spec.layer_visible, layer_opacity=spec.layer_opacity,
                            depth_peeling_used=getattr(scene, 'depth_peeling', None),
                            template='unified (one title, one TOTIM, protected legend row)')
    meta['time']['final_hold_s'] = spec.final_hold
    meta['time']['final_hold_frames'] = spec.hold_frames
    if '3d' in scene.views:
        o = scene.orbit
        meta['camera'] = dict(animated=spec.camera, start=cam0, end=dict(scene.camera_state),
                              focal_point=list(o.focal), distance=o.distance, projection='perspective',
                              start_azimuth=o.start_azimuth, sweep_deg=o.sweep if spec.camera else 0.0,
                              start_elevation=o.start_elevation, elevation=o.elevation,
                              easing='smoothstep' if o.easing else 'linear',
                              progress='u_i = i / (N-1): first frame = start view, last frame = end view')
    else:
        meta['camera'] = dict(animated=False, projection='parallel (map)')
    if spec.particles and result is not None:
        meta['particles'] = dict(mode=spec.particle_mode, count=spec.particle_count, seed=spec.particle_seed,
                                 reference_index=spec.reference_index, reference_totim=float(result.metadata['totim']),
                                 frozen_flow_field=True, porosity=result.metadata.get('porosity_origin'),
                                 paths=len(result.paths), seed_rule='drains', direction='backward (replayed along flow)',
                                 seed_layers=[k + 1 for k in spec.particle_layers],
                                 style=spec.particle_style,
                                 displayed_seed_layers=sorted({_vs.seed_layer(p) + 1
                                                              for p in scene.paths}),
                                 pathlines_shown=len(scene.shown), pathlines_calculated=getattr(scene, 'n_calculated', 0),
                                 pathline_counts=dict(getattr(scene, 'counts', {}) or {},
                                                      shown=len(scene.shown)),
                                 pathline_selection='deterministic: per seed layer ∝ count, evenly spaced by seed bearing',
                                 pathline_opacity=spec.pathline_opacity, pathline_width_px=spec.pathline_width,
                                 particle_size_px_1080=spec.particle_size, trail_opacity=spec.trail_opacity,
                                 layer_colors={f'L{k + 1}': _vs.layer_color(k)
                                               for k in spec.particle_layers},
                                 map_projection=('all pathlines drawn on the map in plan view, independent of the '
                                                 f'map colour layer L{spec.layer + 1}'),
                                 trail_seconds=spec.trail_seconds, speed=spec.particle_speed,
                                 acceleration=(scene.anim.acceleration if spec.particle_mode == 'travel_time' else None))
    else:
        meta['particles'] = None
    meta['video'] = dict(width=spec.width, height=spec.height, fps=spec.fps, duration=spec.duration,
                         frame_count=spec.n_frames, format=spec.fmt, preset=spec.preset)
