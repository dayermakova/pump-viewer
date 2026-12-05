"""MT3DMS / MF6 GWT inventory, concentration exports and GUI startup."""
from __future__ import annotations
import os
import sys
import math
from copy import copy


def _spatial_requested(args):
    return bool(args.export_map or args.export_3d or args.export_section)


def _validate_spatial(args, ds):
    """Use the concentration axis; never select a frame on the flow axis."""
    from .cli import _time_index
    _time_index(ds.heads.time_axis, args.totim)
    g = ds.grid
    if not 1 <= args.layer <= g.nlay:
        raise ValueError(f'Layer {args.layer} outside 1..{g.nlay}')
    line = any(v is not None for v in (args.section_row, args.section_column, args.section_segment))
    if bool(args.export_section) != line:
        raise ValueError('Section line options require --export-section and vice versa')
    if args.section_row is not None and not 1 <= args.section_row <= g.nrow:
        raise ValueError(f'Section row outside 1..{g.nrow}')
    if args.section_column is not None and not 1 <= args.section_column <= g.ncol:
        raise ValueError(f'Section column outside 1..{g.ncol}')
    if args.section_segment is not None and not all(math.isfinite(v) for v in args.section_segment):
        raise ValueError('Section coordinates must be finite')
    if args.ve is not None and not 0.1 <= args.ve <= 30.:
        raise ValueError('--ve must be in range 0.1..30')
    if args.contour_step is not None and (not math.isfinite(args.contour_step) or args.contour_step <= 0):
        raise ValueError('--contour-step must be positive')
    if not 0 < args.section_percentile <= 100:
        raise ValueError('--section-percentile must be in (0, 100]')
    if args.section_layers is not None:
        if (min(args.section_layers) < 1 or max(args.section_layers) > g.nlay or
                len(set(args.section_layers)) != len(args.section_layers)):
            raise ValueError('--section-layers: unique layer numbers within grid required')
        args.section_layers = tuple(k - 1 for k in args.section_layers)
    if args.scale != 'layer' or args.section_scale not in (None, 'robust') or args.vmin is not None or args.vmax is not None:
        raise ValueError('Concentration uses fixed per-layer map and robust section scales; manual/legacy drawdown scales unsupported')
    from pathlib import Path
    outputs = [Path(p).resolve() for p in (args.export_map, args.export_3d, args.export_section,
               args.export_timeseries, args.export_timeseries_png) if p]
    if len(set(outputs)) != len(outputs):
        raise ValueError('Export output paths must be different')
    inputs = {Path(p).resolve() for p in ds.metadata.source_files}
    if inputs.intersection(outputs):
        raise ValueError('An export would overwrite a model input or concentration file')


def _export_spatial(args, ds):
    from .cli import _batch_section
    from .ui.offscreen_export import run as run_offscreen_export
    render_args = copy(args)
    render_args.mode = 'head'  # reused field pipeline, labels use ds.metadata.quantity
    _validate_spatial(render_args, ds)
    step = render_args.contour_step if render_args.contour_step is not None else 1.0
    if render_args.export_map or render_args.export_3d:
        code = run_offscreen_export(render_args, contour_step=step, dataset=ds)
        if code:
            return code
    if render_args.export_section:
        return _batch_section(render_args, step, dataset=ds)
    return 0


def _start_concentration_window(args, pump, base, mapping, component):
    from .ui.main_window import MainWindow
    if not 1 <= args.layer <= pump.grid.nlay:
        raise ValueError(f'Layer {args.layer} outside 1..{pump.grid.nlay}')
    flow = MainWindow(pump, base, mapping, initial_layer=args.layer - 1)
    try:
        flow.source_args = dict(pmwin=args.pmwin, modflow=args.modflow, baseline=args.baseline)
        flow.baseline_path = args.baseline
        flow.show()
        window = flow.open_concentration(component.id, totim=args.totim)
        if window is None:
            raise ValueError(flow.statusBar().currentMessage() or 'Could not open concentration window')
        return flow, window
    except BaseException:
        flow.close()
        raise


def _run_gui(args, pump, base, mapping, component):
    from PySide6.QtWidgets import QApplication
    import pyvista as pv
    app = QApplication.instance() or QApplication(sys.argv[:1])
    pv.OFF_SCREEN = (os.environ.get('QT_QPA_PLATFORM') == 'offscreen')
    flow, window = _start_concentration_window(args, pump, base, mapping, component)
    try:
        if args.gui_smoke:
            from .ui.gui_smoke import run as run_gui_smoke
            return run_gui_smoke(app, window, args.gui_smoke, export_cancel=False)
        return app.exec()
    finally:
        if not flow._closing:
            flow.close()


def run(args):
    from .ui.model import open_scenario, open_modflow_scenario
    from .io.mt3dms import discover_transport, component_dataset, RESULTS_NOT_FOUND
    from .analysis.timeseries import cell_time_series, write_series_csv
    pump, base, mapping = (open_scenario(args.pmwin, args.baseline) if args.pmwin else open_modflow_scenario(args.modflow, args.baseline))
    try:
        g = pump.grid
        inv = (discover_transport(args.pmwin, g.shape) if args.pmwin else getattr(pump.metadata, "gwt_inventory", None))
        if inv is None:
            print("MF6 GWT concentration unavailable: " + "; ".join(pump.metadata.warnings), file=sys.stderr)
            return 3
        if args.list_transport_components:
            print(f'{"MT3DMS" if args.pmwin else "MF6 GWT"} inventory of {args.pmwin or args.modflow}:')
            for e in inv.entries:
                size = 'missing' if e.size is None else f'{e.size} B'
                print(f'  {os.path.basename(e.path):28s} {size:>12s} | {e.format} | {e.purpose} | {e.status}')
            print(f'  {"ICBUND" if args.pmwin else "IDOMAIN"}: {inv.mask.status}' + (f' {inv.mask.counts()}' if inv.mask.known else ''))
            if inv.found:
                for c in inv.components:
                    print(f'component {c.id}: {c.name} | units {c.units} | records {c.metadata.get("records")}')
            else:
                print(RESULTS_NOT_FOUND)
        spatial = _spatial_requested(args)
        series_requested = bool(args.export_timeseries or args.export_timeseries_png)
        if args.list_transport_components and not spatial and not series_requested:
            return 0
        if not inv.found:
            print(f'pump-viewer: {RESULTS_NOT_FOUND}; no concentration file written', file=sys.stderr)
            return 3
        comp = inv.components[0] if not args.component else next(
            (c for c in inv.components if c.id == args.component), None)
        if comp is None:
            print(f'pump-viewer: component {args.component!r} not found; available: '
                  + ', '.join(c.id for c in inv.components), file=sys.stderr)
            return 2
        if series_requested and not args.cell:
            raise ValueError('--data concentration --export-timeseries needs --cell L R C')
        if not spatial and not series_requested:
            if args.gui_smoke and not args.gui_smoke_no_export:
                raise ValueError('Concentration GUI smoke requires --gui-smoke-no-export; animation export is not supported')
            return _run_gui(args, pump, base, mapping, comp)
        if args.gui_smoke:
            raise ValueError('Run GUI smoke separately from exports')
        ds = component_dataset(pump, comp)
        try:
            if spatial:
                code = _export_spatial(args, ds)
                if code:
                    return code
            if not series_requested:
                return 0
            k, i, j = (v - 1 for v in args.cell)
            series = cell_time_series(ds, k, i, j, mode='concentration')
            if args.export_timeseries:
                write_series_csv(args.export_timeseries, series)
                print(f'wrote {args.export_timeseries}')
            if args.export_timeseries_png:
                os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
                from PySide6.QtWidgets import QApplication
                from .ui.observation_panel import render_series_png
                app = QApplication.instance() or QApplication(sys.argv[:1])
                render_series_png(args.export_timeseries_png,
                                  title=f'Cell L{k + 1} R{i + 1} C{j + 1} | Concentration | {comp.id}',
                                  subtitle=f'{series.n_valid} of {len(series.times)} transport steps valid',
                                  series=series, observed=None, totim=None)
                print(f'wrote {args.export_timeseries_png}')
                del app
        finally:
            ds.close()
        return 0
    finally:
        pump.close()
        if base is not None:
            base.close()
