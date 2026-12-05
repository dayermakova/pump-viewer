"""Headless map and 3D PNG export using plain PyVista plotters (no Qt widgets)."""
from __future__ import annotations

from pathlib import Path
import json
import math
import numpy as np

from .model import open_scenario, open_modflow_scenario, compute_bundle
from .head_scale import scan_head_ranges
from .drawdown_scale import scan_drawdown_ranges, choose_drawdown_range
from .scale_geometry import reference_geometry
from .contours import contour_segments, add_contour_labels, contour_label_candidates, thin_contour_labels, label_min_distance
from .view_defaults import default_vertical_exaggeration, choose_block_color_range
from .font_resources import bundled_cyrillic_font


def _display_name(pump):
    name = str(pump.metadata.name)
    if name.lower() not in ('data', 'pmwin'):
        return name
    candidates = set()
    for source in pump.metadata.source_files:
        folder = Path(source).parent
        if folder.is_dir():
            candidates.update(p.stem for p in folder.glob('*.nam') if p.is_file())
    return next(iter(candidates)) if len(candidates) == 1 else name


def _safe_range(value):
    if value is None:
        raise ValueError('No valid active values for the requested colour scale')
    lo, hi = map(float, value)
    if not (math.isfinite(lo) and math.isfinite(hi)):
        raise ValueError('Colour scale contains non-finite limits')
    if lo == hi:
        delta = max(abs(lo) * 1e-9, 1e-9)
        return lo - delta, hi + delta
    return (lo, hi) if lo < hi else (hi, lo)


def _range_label(value):
    return f'({value[0]:.2f}, {value[1]:.2f})'


def _time_unit(pump):
    unit = str(pump.heads.time_axis.unit.value)
    return 'days' if unit in ('days', 'day', 'd') else unit


def _add_reference(plotter, pump, *, block=False, ve=1.0):
    import pyvista as pv

    p0, p1, north_tip, bar = reference_geometry(pump)
    if block:
        low = float(np.min(pump.grid.botm))
        height = float(np.max(pump.grid.top) - np.min(pump.grid.botm))
        z_ref = low + (1.06 * height) * ve
        p0[2] = p1[2] = north_tip[2] = z_ref
    vector = north_tip - p0
    plotter.add_mesh(pv.Line(p0, p1), color='#111827', line_width=5,
                      name='scale_bar', pickable=False, reset_camera=False)
    plotter.add_arrows(np.asarray([p0]), np.asarray([vector]), mag=1.0,
                       color='#111827', name='north_arrow', pickable=False)
    north_label = north_tip + vector / max(float(np.linalg.norm(vector)), 1e-9) * 25.0
    plotter.add_point_labels(np.asarray([north_label]), ['N'], font_size=14,
        text_color='#111827', shape_color='white', shape_opacity=.9,
        show_points=False, always_visible=True, name='north_label')
    plotter.add_point_labels(np.asarray([(p0+p1)*.5]), [f'{bar:g} m'], font_size=11,
        text_color='#111827', shape_color='white', shape_opacity=.9,
        show_points=False, always_visible=True, name='scale_label')


def _add_contours(plotter, pump, values, valid, step, font_size=13, dark=False, line_width=1.25):
    """RC-05: `dark=True` (drawdown on viridis) uses the GUI's high-contrast style: light lines and
    light labels on a dark shape, exactly as the live map does."""
    import pyvista as pv

    coordinates = []
    lines = []
    label_coords = []
    labels = []
    try:
        iterator = contour_segments(pump, values, valid, float(step))
        if iterator is None:
            return
        for level, segments in iterator:
            if not len(segments):
                continue
            points = np.column_stack((segments.reshape(-1, 2),
                                      np.full(segments.shape[0] * 2, .1)))
            offset = len(coordinates)
            coordinates.extend(points.tolist())
            lines.extend([[2, offset + 2*i, offset + 2*i + 1]
                          for i in range(len(segments))])
            label_coords.append(contour_label_candidates(segments))
            labels.append(level)
    except ValueError:
        # Contours are optional decoration; invalid/over-dense intervals must
        # not prevent a scientifically useful map or block export.
        return
    if coordinates:
        mesh = pv.PolyData(np.asarray(coordinates), lines=np.asarray(lines, dtype=np.int64))
        plotter.add_mesh(mesh, color='#f8fafc' if dark else '#263445', line_width=line_width,
                         name='contours', pickable=False, reset_camera=False)
        xy, texts = thin_contour_labels(labels, label_coords, step=float(step),
                                        min_distance=label_min_distance(pump))
        add_contour_labels(plotter, [[float(x), float(y), .2] for x, y in xy], texts, font_size=font_size,
                           text_color='#f8fafc' if dark else '#111827',
                           shape_color='#111827' if dark else 'white')


def _configure_scalar_bar_font(actor, font_path):
    if actor is None or not font_path:
        return
    for prop in (actor.GetTitleTextProperty(), actor.GetLabelTextProperty()):
        if prop is None:
            continue
        if hasattr(prop, 'SetFontFamily'):
            prop.SetFontFamily(4)
        elif hasattr(prop, 'SetFontFamilyToFile'):
            prop.SetFontFamilyToFile()
        prop.SetFontFile(font_path)


def _write_metadata(path, metadata):
    Path(str(path) + '.json').write_text(
        json.dumps(metadata, ensure_ascii=False, indent=2, allow_nan=False, default=str),
        encoding='utf-8')


def _field_label(pump, args):
    if getattr(pump.metadata, 'quantity', None) == 'concentration':
        return 'Concentration', pump.metadata.quantity_units
    if args.mode == 'drawdown':
        reference = getattr(args, '_reference_short', None)
        return ('Δh vs '+reference if reference else 'Δh'), 'm'
    return 'Head', 'm'


def _field_metadata(pump, args):
    label, units = _field_label(pump, args)
    if label == 'Concentration':
        return {'data_mode': 'concentration', 'quantity_units': units,
                'component_id': getattr(pump.metadata, 'transport_component_id', None)}
    return {'data_mode': args.mode, **({'reference': args._reference_label} if getattr(args, '_reference_label', None) else {})}


def _export_map(pump, bundle, args, *, values, valid, color_range, contour_step, size):
    import pyvista as pv
    from .geometry import map_grid, set_values

    label, units = _field_label(pump, args)
    path = Path(args.export_map)
    path.parent.mkdir(parents=True, exist_ok=True)
    mesh = map_grid(pump)
    set_values(mesh, np.asarray(values[args.layer - 1]).reshape(-1),
               np.asarray(valid[args.layer - 1]).reshape(-1), map_view=True)
    plotter = pv.Plotter(off_screen=True, window_size=size)
    font_path = bundled_cyrillic_font()
    try:
        plotter.set_background('white')
        actor = plotter.add_mesh(mesh, scalars='value', cmap='viridis', clim=color_range,
            nan_color='lightgray', show_scalar_bar=False, name='map', reset_camera=False)
        plotter.view_xy()
        plotter.enable_parallel_projection()
        _add_reference(plotter, pump)
        _add_contours(plotter, pump, values[args.layer - 1], valid[args.layer - 1], contour_step,
                      dark=getattr(args, 'mode', 'head') == 'drawdown')     # RC-05
        scalar_bar = plotter.add_scalar_bar(
            title=f'{label}, {units}',
            mapper=actor.mapper, vertical=False, position_x=.25, position_y=.035,
            width=.55, height=.08, title_font_size=18, label_font_size=14,
            n_labels=5, fmt='%.2f')
        _configure_scalar_bar_font(scalar_bar, font_path)
        model = _display_name(pump)
        plotter.add_text(f'{model} | Map | L{args.layer} | {label}',
                         position='upper_left', font_size=13, color='#172535', font_file=font_path)
        plotter.add_text(
            f'TOTIM {bundle.totim:g} {_time_unit(pump)} | range {_range_label(color_range)}',
            position=(.01, .92), viewport=True, font_size=10, color='#263445', font_file=font_path)
        plotter.add_text('Gray: dry / inactive / missing', position='lower_right',
                         font_size=9, color='#263445')
        plotter.reset_camera()
        plotter.screenshot(str(path), window_size=size, return_img=False)
    finally:
        plotter.close()
    if not path.is_file() or path.stat().st_size == 0:
        raise OSError(f'Off-screen map renderer did not create {path}')
    _write_metadata(path, {
        'model': _display_name(pump), 'source_files': pump.metadata.source_files,
        'time_index': bundle.time_index, 'totim': bundle.totim,
        'time_unit': _time_unit(pump), 'layer': args.layer,
        **_field_metadata(pump, args), 'color_range': color_range, 'view': 'map',
        'length_unit': pump.metadata.length_unit, 'warnings': pump.metadata.warnings,
        'contour_interval': contour_step, 'invalid_cell_color': 'lightgray',
        'scale_scope': 'per layer, all saved times' if args.mode == 'head' else args.scale,
        'renderer': 'pyvista-off-screen'})


def _export_block(pump, bundle, args, *, values, valid, map_range, full_range, size, ve):
    import pyvista as pv
    from .geometry import block_layer, set_values

    field_label, units = _field_label(pump, args)
    path = Path(args.export_3d)
    path.parent.mkdir(parents=True, exist_ok=True)
    scope = getattr(args, 'block_scope', 'all')
    color_scope = getattr(args, 'block_scale', 'map')
    effective_color_scope = color_scope
    block_range = choose_block_color_range(map_range, full_range, scope=effective_color_scope)
    block_range = _safe_range(block_range)
    selected = range(pump.grid.nlay) if scope == 'all' else (args.layer - 1,)
    plotter = pv.Plotter(off_screen=True, window_size=size)
    font_path = bundled_cyrillic_font()
    try:
        plotter.set_background('white')
        first_actor = None
        layer_count = 0
        for k in selected:
            mesh = block_layer(pump, k, ve, True)
            if not mesh.n_cells:
                continue
            set_values(mesh, values, valid)
            actor = plotter.add_mesh(mesh, scalars='value', cmap='viridis',
                clim=block_range, nan_color='lightgray', show_scalar_bar=False,
                name=f'layer{k}', opacity=1.0, reset_camera=False)
            if first_actor is None:
                first_actor = actor
            layer_count += 1
            edges = mesh.extract_surface().extract_feature_edges(
                feature_angle=45, boundary_edges=True, non_manifold_edges=False,
                manifold_edges=False, feature_edges=True)
            if edges.n_points:
                plotter.add_mesh(edges, color='#344454', line_width=1,
                    name=f'layer_edges{k}', pickable=False, reset_camera=False)
        if first_actor is None:
            raise ValueError('3D block contains no active cells')
        plotter.add_axes()
        _add_reference(plotter, pump, block=True, ve=ve)
        scalar_bar = plotter.add_scalar_bar(
            title=f'{field_label}, {units}',
            mapper=first_actor.mapper, vertical=False, position_x=.25, position_y=.035,
            width=.55, height=.08, title_font_size=18, label_font_size=14,
            n_labels=5, fmt='%.2f')
        _configure_scalar_bar_font(scalar_bar, font_path)
        center = np.asarray(plotter.center, dtype=float)
        span = max(float(np.sum(pump.grid.delr)), float(np.sum(pump.grid.delc)))
        angle = np.deg2rad(pump.transform.rotation_deg)
        direction = np.array([np.cos(angle)-np.sin(angle), np.sin(angle)+np.cos(angle), .8])
        plotter.camera_position = [center + span*direction, center, (0, 0, 1)]
        plotter.reset_camera()
        label = 'All layers' if scope == 'all' else f'L{args.layer}'
        model = _display_name(pump)
        plotter.add_text(f'{model} | 3D block | {label} | {field_label}',
                         position='upper_left', font_size=13, color='#172535', font_file=font_path)
        plotter.add_text(
            f'TOTIM {bundle.totim:g} {_time_unit(pump)} | VE ×{ve:g} | X east, Y north, Z up',
            position=(.01, .92), viewport=True, font_size=10, color='#263445', font_file=font_path)
        plotter.add_text('Gray: dry / inactive / missing', position='lower_right',
                         font_size=9, color='#263445')
        plotter.screenshot(str(path), window_size=size, return_img=False)
    finally:
        plotter.close()
    if not path.is_file() or path.stat().st_size == 0:
        raise OSError(f'Off-screen 3D renderer did not create {path}')
    _write_metadata(path, {
        'model': _display_name(pump), 'source_files': pump.metadata.source_files,
        'time_index': bundle.time_index, 'totim': bundle.totim,
        'time_unit': _time_unit(pump), 'layer': args.layer,
        **_field_metadata(pump, args), 'color_range': block_range,
        'block_scope': scope, 'block_color_scale': effective_color_scope,
        'vertical_exaggeration': ve, 'view': 'block',
        'length_unit': pump.metadata.length_unit, 'warnings': pump.metadata.warnings,
        'contour_interval': getattr(args, 'contour_step', None),
        'invalid_cell_color': 'lightgray',
        'scale_scope': ('match selected map layer' if effective_color_scope == 'map'
                        else 'all layers, all saved times (full range)'),
        'visible_layer_count': layer_count, 'renderer': 'pyvista-off-screen'})


def run(args, *, contour_step=None, size=(1920, 1080), dataset=None):
    """Render requested map/block PNGs without Qt or pyvistaqt."""
    from pump_viewer.cli import _time_index

    pump, baseline, mapping = ((dataset, None, None) if dataset is not None else
                               (open_scenario(args.pmwin, args.baseline) if args.pmwin
                                else open_modflow_scenario(args.modflow, args.baseline)))
    try:
        if args.layer > pump.grid.nlay:
            raise ValueError(f'Layer {args.layer} outside 1..{pump.grid.nlay}')
        if args.mode == 'drawdown' and baseline is None:
            raise ValueError('--mode drawdown requires --baseline')
        index = _time_index(pump.heads.time_axis, args.totim)
        bundle = compute_bundle(pump, baseline, mapping, index, 0, 0)
        if args.mode == 'drawdown' and baseline is not None:
            from .model import reference_label, reference_short
            args._reference_label = reference_label(baseline)
            args._reference_short = reference_short(baseline)
        if args.mode == 'drawdown':
            if bundle.drawdown is None:
                raise ValueError('Drawdown data unavailable')
            values = np.asarray(np.ma.getdata(bundle.drawdown), dtype=float)
            valid = ~np.ma.getmaskarray(bundle.drawdown)
            ranges = scan_drawdown_ranges(pump, baseline, mapping, percentile=args.robust_pctl)
            map_range = choose_drawdown_range(ranges, mode=args.scale,
                layer_index=args.layer - 1,
                manual=(args.vmin, args.vmax) if args.scale == 'manual' else None)
            full_range = ranges.exact_global_range or ranges.global_range
        else:
            values = np.asarray(bundle.heads, dtype=float)
            valid = np.asarray(bundle.valid_mask, dtype=bool)
            head_ranges = scan_head_ranges(pump)
            map_range = head_ranges[args.layer - 1]
            all_ranges = [item for item in head_ranges if item is not None]
            full_range = ((min(item[0] for item in all_ranges),
                           max(item[1] for item in all_ranges)) if all_ranges else None)
        map_range = _safe_range(map_range)
        ve = float(args.ve) if args.ve is not None else default_vertical_exaggeration(pump.grid)
        if args.export_map:
            _export_map(pump, bundle, args, values=values, valid=valid,
                        color_range=map_range, contour_step=contour_step or 1.0, size=size)
        if args.export_3d:
            _export_block(pump, bundle, args, values=values, valid=valid,
                          map_range=map_range, full_range=full_range, size=size, ve=ve)
        return 0
    finally:
        if dataset is None:
            if baseline is not None:
                baseline.close()
            pump.close()
