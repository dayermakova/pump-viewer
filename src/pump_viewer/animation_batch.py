"""Headless animation export (V1 stage 8): `pump-viewer --export-animation …`. No Qt is imported."""
from __future__ import annotations
import json
import signal
import sys
from pathlib import Path

from pump_viewer.animation.export_spec import ExportSpec, ExportError, RESOLUTIONS


def add_arguments(parser):
    a = parser.add_argument_group('animation export (V1 stage 8, headless, no GUI)')
    a.add_argument('--export-animation', metavar='FILE', help='MP4 / GIF file or PNG-sequence directory')
    a.add_argument('--animation-view', choices=['map', '3d', 'combined'], default='3d')
    a.add_argument('--animation-format', choices=['mp4', 'gif', 'png'], help='Default: from the file extension')
    a.add_argument('--animation-duration', type=float, default=10.0, help='Seconds of video')
    a.add_argument('--animation-fps', type=int, choices=[15, 24, 30], default=24)
    a.add_argument('--animation-resolution', default='1920x1080', help='1280x720 / 1920x1080 (or 720p / 1080p)')
    a.add_argument('--animation-start', type=float, help='First saved TOTIM (default: first)')
    a.add_argument('--animation-end', type=float, help='Last saved TOTIM (default: last)')
    a.add_argument('--animation-model-time', action='store_true', help='Animate saved model time steps')
    a.add_argument('--animation-camera', action='store_true', help='Camera orbit')
    a.add_argument('--animation-orbit-angle', type=float, default=None, help='Degrees (default 60)')
    a.add_argument('--animation-orbit-duration', type=float, help='Seconds (default: whole video)')
    a.add_argument('--animation-orbit-elevation', type=float, default=35.0)
    a.add_argument('--animation-counter-clockwise', action='store_true')
    a.add_argument('--animation-particles', action='store_true', help='Animated particles (frozen reference field)')
    a.add_argument('--animation-particle-count', type=int, default=None)
    a.add_argument('--animation-particle-mode', choices=['illustrative', 'estimated'], default='illustrative')
    a.add_argument('--animation-reference-totim', type=float, help='Frozen reference flow field (saved TOTIM)')
    a.add_argument('--animation-particle-layers', nargs='+', type=int, help='Seed layers, 1-based (default --layer)')
    a.add_argument('--animation-block-opacity', type=float, default=None)
    a.add_argument('--animation-all-layers', choices=['yes', 'no'], default='yes')
    a.add_argument('--animation-cutaway', choices=['on', 'off'], default='on')
    a.add_argument('--animation-preset', choices=['presentation', 'none'], default='presentation')
    a.add_argument('--animation-spec', metavar='JSON', help='Frozen ExportSpec written by the GUI')
    a.add_argument('--animation-progress', action='store_true', help='JSON progress lines on stdout')
    a.add_argument('--animation-cancel-file', metavar='PATH',
                   help='cancel the export as soon as this file exists (portable alternative to SIGINT/'
                        'SIGTERM/CTRL_BREAK; exit code 4, partial output removed, previous file kept)')
    a.add_argument('--ffmpeg-path', metavar='EXE', help='Explicit FFmpeg executable')
    v = parser.add_argument_group('animation style (V1 stage 9.4/9.5, shared with the GUI)')
    v.add_argument('--animation-style', choices=['scientific', 'presentation'], help='Default: from --animation-preset')
    v.add_argument('--animation-max-pathlines', type=int, help='Displayed reference lines (all calculated are kept)')
    v.add_argument('--animation-display-layers', nargs='+', type=int, help='Seed layers drawn, 1-based (default all)')
    v.add_argument('--animation-no-pathlines', action='store_true', help='Hide reference lines; particles keep moving')
    v.add_argument('--animation-color-mode', choices=['field', 'geometry'], help='3D colours: quantitative field / layer geometry')
    v.add_argument('--animation-layer-opacity', nargs='+', type=float, help='Opacity per model layer L1..Ln')
    v.add_argument('--animation-hide-layers', nargs='+', type=int, help='Model layers hidden in 3D, 1-based')
    v.add_argument('--animation-final-hold', type=float, choices=[0.0, 1.0, 2.0], help='Seconds holding the last step')
    v.add_argument('--animation-preview', action='store_true', help='Only write start / middle / end control frames (PNG)')


def _resolution(text):
    t = text.lower().replace('×', 'x')
    if t in RESOLUTIONS:
        return RESOLUTIONS[t]
    w, h = (int(v) for v in t.split('x'))
    return w, h


def spec_from_args(args, pump):
    from pump_viewer.cli import _time_index
    from pump_viewer.ui.view_defaults import default_vertical_exaggeration
    axis = pump.heads.time_axis
    out = args.export_animation
    fmt = args.animation_format or {'.mp4': 'mp4', '.gif': 'gif'}.get(Path(out).suffix.lower(), 'png')
    w, h = _resolution(args.animation_resolution)
    start = _time_index(axis, args.animation_start) if args.animation_start is not None else 0
    end = _time_index(axis, args.animation_end) if args.animation_end is not None else len(axis) - 1
    fixed = _time_index(axis, args.totim) if args.totim is not None else end
    ref = _time_index(axis, args.animation_reference_totim) if args.animation_reference_totim is not None else None
    if args.layer < 1 or args.layer > pump.grid.nlay:
        raise ExportError(f'--layer outside 1..{pump.grid.nlay}')
    spec = ExportSpec(output=out, view=args.animation_view, fmt=fmt, width=w, height=h, fps=args.animation_fps,
                      duration=args.animation_duration, mode=args.mode, layer=args.layer - 1,
                      all_layers=args.animation_all_layers == 'yes',
                      ve=float(args.ve) if args.ve is not None else default_vertical_exaggeration(pump.grid),
                      cutaway=args.animation_cutaway == 'on', model_time=args.animation_model_time,
                      start_index=start, end_index=end, fixed_index=fixed, camera=args.animation_camera,
                      orbit_elevation=args.animation_orbit_elevation, orbit_duration=args.animation_orbit_duration,
                      orbit_clockwise=not args.animation_counter_clockwise, particles=args.animation_particles,
                      particle_mode='travel_time' if args.animation_particle_mode == 'estimated' else 'illustrative',
                      reference_index=ref,
                      particle_layers=tuple(k - 1 for k in (args.animation_particle_layers or [args.layer])),
                      porosity=getattr(args, 'particle_porosity', None), ffmpeg_path=args.ffmpeg_path)
    if args.animation_preset == 'presentation':
        spec = spec.with_preset('presentation')
    from dataclasses import replace
    over = {}
    if args.animation_orbit_angle is not None: over['orbit_angle'] = args.animation_orbit_angle
    if args.animation_particle_count is not None: over['particle_count'] = args.animation_particle_count
    if args.animation_block_opacity is not None: over['block_opacity'] = args.animation_block_opacity
    if args.animation_style == 'presentation' and spec.particle_style != 'presentation':
        spec = spec.with_preset('presentation')
    if args.animation_style == 'scientific':
        over.update(particle_style='scientific', max_pathlines=None, pathline_opacity=0.30, pathline_width=1.0,
                    particle_size=4.0, trail_opacity=0.85)
    if args.animation_max_pathlines is not None: over['max_pathlines'] = args.animation_max_pathlines
    if args.animation_display_layers: over['display_layers'] = tuple(k - 1 for k in args.animation_display_layers)
    if args.animation_no_pathlines: over['show_pathlines'] = False
    if args.animation_color_mode: over['color_mode'] = args.animation_color_mode
    if args.animation_layer_opacity: over['layer_opacity'] = tuple(args.animation_layer_opacity)
    if args.animation_hide_layers:
        hidden = {k - 1 for k in args.animation_hide_layers}
        over['layer_visible'] = tuple(k not in hidden for k in range(pump.grid.nlay))
    if args.animation_final_hold is not None: over['final_hold'] = args.animation_final_hold
    return replace(spec, **over) if over else spec


def run(args):
    from pump_viewer.ui.model import open_scenario, open_modflow_scenario
    from pump_viewer.animation.exporter import export_animation, COMPLETED, CANCELLED
    from pump_viewer.animation.offscreen import check_offscreen, OffscreenUnavailable
    cancelled = {'flag': False}
    def _cancel(*_):
        cancelled['flag'] = True
    signal.signal(signal.SIGTERM, _cancel)
    signal.signal(signal.SIGINT, _cancel)
    if hasattr(signal, 'SIGBREAK'):                  # Windows: CTRL_BREAK_EVENT from a parent process
        signal.signal(signal.SIGBREAK, _cancel)
    cancel_file = Path(args.animation_cancel_file) if getattr(args, 'animation_cancel_file', None) else None
    def is_cancelled():
        return cancelled['flag'] or (cancel_file is not None and cancel_file.exists())
    pump, base, mapping = (open_scenario(args.pmwin, args.baseline) if args.pmwin
                           else open_modflow_scenario(args.modflow, args.baseline))
    try:
        if args.animation_spec:
            spec = ExportSpec.from_dict(json.loads(Path(args.animation_spec).read_text(encoding='utf-8')))
        else:
            spec = spec_from_args(args, pump)
        spec.validate(len(pump.heads.time_axis))
        if spec.mode == 'drawdown' and base is None:
            raise ExportError('--mode drawdown requires --baseline')
        try:
            check_offscreen()
        except OffscreenUnavailable as exc:
            print(f'pump-viewer: {exc}', file=sys.stderr); return 3
        def progress(p):
            if args.animation_progress:
                print(json.dumps(p), flush=True)
        if args.animation_preview:
            from pump_viewer.animation.exporter import export_preview
            files = export_preview(spec, pump, base, mapping, baseline_path=args.baseline)
            frozen = Path(str(spec.output) + '.frozen_spec.json')      # 9.5: preset frozen before the final render
            frozen.write_text(spec.to_json(), encoding='utf-8')
            files.append(str(frozen))
            print('pump-viewer: preview frames -> ' + ', '.join(files), file=sys.stderr)
            return 0
        meta = export_animation(spec, pump, base, mapping, progress=progress, cancel=is_cancelled,
                                baseline_path=args.baseline)
        if args.animation_progress:
            print(json.dumps(dict(done=meta['result'], error=meta.get('error'), cancelled_at=meta.get('cancelled_at'))), flush=True)
        if meta['result'] == COMPLETED:
            print(f'pump-viewer: exported {spec.n_frames} frames -> {meta["output"]}', file=sys.stderr)
            return 0
        print(f'pump-viewer: animation export {meta["result"]}: {meta.get("error", "")}', file=sys.stderr)
        return 4 if meta['result'] == CANCELLED else 2
    finally:
        if base is not None:
            base.close()
        pump.close()
