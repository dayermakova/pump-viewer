"""Interactive and deterministic batch PNG export entry point."""
from __future__ import annotations
import argparse
from pump_viewer import __display_version__
from pump_viewer.ui.view_defaults import default_vertical_exaggeration
import math
import os
import sys


def _time_index(axis, requested):
    """Select an existing saved TOTIM exactly; never manufacture days."""
    if requested is None:
        return 0
    found = [
        i for i in range(len(axis))
        if abs(axis.by_index(i).totim - requested) <= 1e-7 * max(1., abs(requested))
    ]
    if not found:
        choices = ', '.join(f'{axis.by_index(i).totim:g}' for i in range(min(len(axis), 20)))
        raise ValueError(f'TOTIM {requested:g} not saved in model (first available: {choices})')
    if len(found) > 1:
        raise ValueError(f'TOTIM {requested:g} is ambiguous ({len(found)} saved frames)')
    return found[0]


def _section_line_from_args(args):
    from .analysis.section import SectionLine
    if args.section_row is not None:
        return SectionLine.row(args.section_row - 1)
    if args.section_column is not None:
        return SectionLine.column(args.section_column - 1)
    if args.section_segment is not None:
        return SectionLine.segment(args.section_segment[:2], args.section_segment[2:])
    return None


def _batch_section(args, contour_step, *, dataset=None):
    """CPU-only QImage output; no MainWindow/VTK context for section-only batch."""
    os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
    from .ui.model import open_scenario, open_modflow_scenario
    from .analysis.section import SectionService
    from .analysis.section_quality import scan_section_scale, scan_section_head_scale, scale_label, profile_statistics
    from .ui.drawdown_scale import scan_drawdown_ranges
    pump, base, mapping = ((dataset, None, None) if dataset is not None else
                           (open_scenario(args.pmwin, args.baseline) if args.pmwin
                            else open_modflow_scenario(args.modflow, args.baseline)))
    try:
        index = _time_index(pump.heads.time_axis, args.totim)
        profile = SectionService().calculate(pump, _section_line_from_args(args), index, base, mapping)
        if args.section_stats:
            import json
            # ASCII escaping keeps redirected Windows cp1252 stdout safe.
            print(json.dumps(profile_statistics(profile,pump),ensure_ascii=True,indent=2,allow_nan=False))
        if not args.export_section:
            return 0
        from PySide6.QtWidgets import QApplication
        from .ui.section_view import SectionCanvas, export_section
        app = QApplication.instance() or QApplication(sys.argv[:1])
        policy = args.section_scale
        details = {}
        if args.mode == 'head':
            policy = 'head'
            result = scan_section_head_scale(pump,percentile=args.section_percentile,layers=args.section_layers)
            limits = result.robust
            scope = scale_label(result,'robust') if limits is not None else 'no valid active values in target layers'
            details = dict(target_layers=[k+1 for k in result.layers],percentile=result.percentile,
                           frames=result.frames,active_count=result.active_count,suspect_count=result.suspect_count)
        elif policy == 'manual':
            limits = tuple(sorted((args.vmin,args.vmax)))
            scope = 'manual'
        elif policy == 'legacy':
            dd = scan_drawdown_ranges(pump,base,mapping,percentile=args.robust_pctl)
            limits = dd.global_range
            scope = f'legacy D, all layers/frames, p{args.robust_pctl:g} (before QC)'
        else:
            result = scan_section_scale(pump,base,mapping,percentile=args.section_percentile,layers=args.section_layers)
            limits = result.robust if policy=='robust' else result.global_range
            scope = scale_label(result,policy)
            details = dict(target_layers=[k+1 for k in result.layers],percentile=result.percentile,
                           frames=result.frames,active_count=result.active_count,suspect_count=result.suspect_count)
            if policy=='robust' and limits is None and result.global_range is not None:
                limits = result.global_range
                scope = 'no target active cells; global QC'
        time_unit = pump.heads.time_axis.unit.value
        canvas = SectionCanvas()
        if args.mode == 'drawdown' and base is not None:
            from .ui.model import reference_short
            canvas.quantity_label = f'Δh vs {reference_short(base)}, m'
        if getattr(pump.metadata, 'quantity', None) == 'concentration':
            canvas.quantity_label = f'Concentration, {pump.metadata.quantity_units}'
            policy = 'concentration'
            if limits is None:
                raise ValueError('No valid concentrations for section scale')
            from pathlib import Path
            Path(args.export_section).parent.mkdir(parents=True, exist_ok=True)
        canvas.scale_policy, canvas.scale_details = policy, details
        canvas.cell_grid = args.section_cell_grid
        canvas.set_data(profile, mode=args.mode, limits=limits, ve=args.ve if args.ve is not None else default_vertical_exaggeration(pump.grid), step=contour_step,
                        model_name=pump.metadata.name, time_unit='days' if time_unit=='days' else time_unit,
                        scale_scope=scope)
        export_section(canvas,args.export_section,pump,base,mapping=mapping,percentile=args.section_percentile if policy in ('robust','head','concentration') else args.robust_pctl)
        return 0
    finally:
        if dataset is None:
            if base is not None:
                base.close()
            pump.close()


def main(argv=None):
    actual = list(sys.argv[1:] if argv is None else argv)
    if actual and actual[0] == "vtk-export":
        from .vtk_cli import main as vtk_main
        return vtk_main(actual[1:])
    if actual and actual[0] == "release-smoke":
        from .release_smoke import main as smoke_main
        return smoke_main(actual[1:])
    if actual and actual[0] == "diagnose":
        from .diagnose_cli import main as diagnose_main
        return diagnose_main(actual[1:])
    if actual and actual[0] == "run":
        from .run_cli import main as run_main
        return run_main(actual[1:])
    if actual and actual[0] == "report":
        from .report_cli import main as report_main
        return report_main(actual[1:])
    if actual and actual[0] in ("contours", "gis-export"):
        from .gis_cli import main as gis_main
        return gis_main(actual[1:], command=actual[0])
    if actual and actual[0] == "benchmark":
        from .benchmark_cli import main as benchmark_main
        return benchmark_main(actual[1:])
    if actual and actual[0] == "modpath":
        from .modpath_cli import main as modpath_main
        return modpath_main(actual[1:])
    if actual and actual[0] == "disv":
        from .disv_cli import main as disv_main
        return disv_main(actual[1:])
    if actual and actual[0] == "zonebudget":
        from .zonebudget_cli import main as zonebudget_main
        return zonebudget_main(actual[1:])
    if actual and actual[0] == "calibrate":
        from .calibration_cli import main as calibration_main
        return calibration_main(actual[1:])
    if actual and actual[0] == "compare":
        from .comparison_cli import main as compare_main
        return compare_main(actual[1:])
    parser = argparse.ArgumentParser(prog='pump-viewer', epilog="Subcommands: vtk-export, compare, calibrate, zonebudget, disv, modpath, benchmark, contours, gis-export, report, run, diagnose, release-smoke (each supports --help).")
    parser.add_argument('--version', action='version', version=f'%(prog)s {__display_version__}')
    parser.add_argument('--pmwin', help='PMWIN project directory')
    parser.add_argument('--modflow', help='MF2005/NWT or MF6 GWF/DIS: .nam, mfsim.nam or directory')
    parser.add_argument('--baseline', help='NPZ natural_heads, one-frame HEAD, @first-saved, @strt, @saved:INDEX:TOTIM, @steady:INDEX:TOTIM (structured)')
    parser.add_argument('--export-map', metavar='PNG', help='Batch-export 2D PNG and PNG.json')
    parser.add_argument('--export-3d', metavar='PNG', help='Batch-export 3D PNG and PNG.json')
    parser.add_argument('--export-section', metavar='PNG', help='Export vertical section of all layers and PNG.json')
    parser.add_argument('--export-particles', metavar='PNG', help='Instantaneous pathlines and PNG.json (map)')
    parser.add_argument('--particle-layers', nargs='+', type=int, help='Seed layers (1-based); defaults to --layer')
    parser.add_argument('--particle-direction', choices=['forward','backward','both'], default='backward')
    parser.add_argument('--particle-seeds', choices=['drains','grid','click'], default='drains')
    parser.add_argument('--particle-cell', nargs=3, type=int, metavar=('L','R','C'))
    parser.add_argument('--particle-porosity', type=float, help='User override: uniform effective porosity')
    parser.add_argument('--particle-porosity-file', metavar='TXT',
                        help='User override: spatial effective porosity (PMWIN ASCII matrices per layer)')
    parser.add_argument('--particle-scenario', choices=['pumping','natural','both'], default='pumping')
    parser.add_argument('--particle-natural', metavar='PROJECT', help='Explicit natural project with heads and CBC')
    parser.add_argument('--export-budget', metavar='PNG', help='Export water budget and PNG.json')
    parser.add_argument('--export-budget-csv', metavar='CSV', help='Export budget table and CSV.json')
    parser.add_argument('--budget-view', choices=['chart','table'], default='chart')
    parser.add_argument('--budget-quantity', choices=['rate','cumulative','period'], default='rate')
    scope = parser.add_mutually_exclusive_group()
    scope.add_argument('--budget-layer', type=int)
    scope.add_argument('--budget-zone', type=int)
    parser.add_argument('--budget-zones', metavar='FILE')
    parser.add_argument('--budget-step', type=int, help='Step number (1-based)')
    parser.add_argument('--budget-period', type=int, default=1, help='Period number (1-based) for --budget-step')
    section = parser.add_mutually_exclusive_group()
    section.add_argument('--section-row', type=int, help='Section row, MODFLOW (1-based)')
    section.add_argument('--section-column', '--section-col', dest='section_column', type=int, help='Section column, MODFLOW (1-based)')
    section.add_argument('--section-segment', '--section-points', dest='section_segment', nargs=4, type=float,
                         metavar=('X1','Y1','X2','Y2'), help='Two points in local model coordinates')
    parser.add_argument('--section-scale', choices=['robust','global','legacy','manual'], default=None,
                        help='Section drawdown scale (default robust; legacy = former D scale)')
    parser.add_argument('--section-percentile', type=float, default=99.8, help='Central percentile for robust section scale')
    parser.add_argument('--section-layers', type=int, nargs='+', help='Target layers for robust scale (1-based)')
    parser.add_argument('--section-stats', action='store_true', help='JSON diagnostics for selected section; no Qt without PNG')
    parser.add_argument('--section-cell-grid', action='store_true', help='Draw vertical section cell boundaries')
    parser.add_argument('--ve', type=float, default=None, help='Vertical exaggeration (0.1..30; default 20)')
    parser.add_argument('--layer', type=int, default=1, help='MODFLOW layer number, 1-based (default: 1)')
    parser.add_argument('--mode', choices=['head', 'drawdown', 'concentration'], default='head', help='Data mode for the viewer or exports (default: head)')
    parser.add_argument('--totim', type=float, help='Exact saved TOTIM (default: last for PMWIN viewer; first for batch exports and MF6 viewer)')
    parser.add_argument('--contour-step', type=float, default=None,
                        help='Contour interval in field units (default: 1 for head/concentration, 0.5 for drawdown)')
    parser.add_argument('--scale', choices=['layer', 'global', 'manual'], default='layer',
                        help='Drawdown scale scope for exports (default: layer)')
    parser.add_argument('--block-scale', choices=['map', 'full'], default='map',
                        help='3D colour range: match selected map layer or use full all-layer range')
    parser.add_argument('--block-scope', choices=['all', 'selected'], default='all',
                        help='3D geometry: all layers or selected layer only (default: all)')
    parser.add_argument('--vmin', type=float, help='Manual color scale minimum (with --scale manual)')
    parser.add_argument('--vmax', type=float, help='Manual color scale maximum (with --scale manual)')
    parser.add_argument('--robust-pctl', type=float, default=100.0,
                        help='Robust central percentile for drawdown scales, e.g. 99.5 (default: 100)')
    parser.add_argument('--export-timeout', type=float, default=180.,
                        help='Maximum seconds for batch render and scans')
    obs = parser.add_argument_group('observations and cell time series')
    obs.add_argument('--list-observations', action='store_true', help='List PMWIN observation files and points')
    obs.add_argument('--export-observations', metavar='CSV', help='Export observation points (1-based indices)')
    obs.add_argument('--observation-id', metavar='ID', help='Observation point id (e.g. head:12) or head point name')
    obs.add_argument('--cell', nargs=3, type=int, metavar=('LAYER', 'ROW', 'COLUMN'), help='Cell, 1-based')
    obs.add_argument('--export-timeseries', metavar='CSV', help='Head/Δh (--mode) of the cell over all stored steps')
    obs.add_argument('--export-timeseries-png', metavar='PNG', help='Time-series plot PNG (headless)')
    tr = parser.add_argument_group('MT3DMS / MF6 GWT transport (read-only)')
    tr.add_argument('--list-transport-components', action='store_true',
                    help='Inventory of MT3DMS or MF6 GWT concentrations')
    tr.add_argument('--data', choices=['head', 'drawdown', 'concentration', 'compaction', 'subsidence'],
                    help='Quantity for viewer and exports (concentration = MT3DMS or MF6 GWT; '
                         'compaction / subsidence = MODFLOW IBS/SUB/SWT output)')
    tr.add_argument('--component', metavar='ID', help='Transport component id (e.g. MT3D001 or solute)')
    de = parser.add_argument_group('Compaction / subsidence (read-only, V1 stage 5)')
    de.add_argument('--list-deformation-results', action='store_true',
                    help='List IBS/SUB/SWT packages, deformation outputs and observation files')
    de.add_argument('--units', choices=['m', 'mm'], default='m',
                    help='Display/export units of compaction / subsidence (source arrays unchanged)')
    from .animation_batch import add_arguments as _anim_args
    _anim_args(parser)
    parser.add_argument('--gui-smoke', metavar='JSON',
                        help='Platform smoke test: open the main window with the model, screenshot, run and '
                             'cancel one background export, close; report to JSON (exit 0 = all passed)')
    parser.add_argument('--gui-smoke-no-export', action='store_true', help=argparse.SUPPRESS)
    parser.add_argument('--gui-smoke-dialogs', action='store_true', help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    if args.mode == 'concentration':
        if args.data not in (None, 'concentration'):
            parser.error('--mode concentration conflicts with --data')
        args.data = 'concentration'
    if args.data == 'concentration':
        if args.mode == 'drawdown':
            parser.error('Concentration is not drawdown')
        args.mode = 'head'  # internal scalar-field renderer, not hydraulic head
        if any((args.export_animation, args.animation_spec, args.list_deformation_results,
                args.list_observations, args.export_observations, args.export_particles,
                args.export_budget, args.export_budget_csv, args.section_stats)):
            parser.error('Run concentration separately from animation, observations, particles, budget and section diagnostics')
    if args.export_animation or args.animation_spec:
        if bool(args.pmwin) == bool(args.modflow):
            parser.error('Animation export requires --pmwin or --modflow')
        if args.animation_spec and not args.export_animation:
            args.export_animation = 'from-spec'
        try:
            from .animation_batch import run as run_animation
            return run_animation(args)
        except Exception as exc:
            print(f'pump-viewer: {exc}', file=sys.stderr)
            return 2
    if args.list_deformation_results or args.data in ('compaction', 'subsidence'):
        if not args.pmwin:
            parser.error('deformation commands require --pmwin')
        if args.cell and min(args.cell) < 1:
            parser.error('--cell indices are 1-based')
        try:
            from .deformation_batch import run as run_deformation
            return run_deformation(args)
        except Exception as exc:
            print(f'pump-viewer: {exc}', file=sys.stderr)
            return 2
    if args.data in ('head', 'drawdown'):
        args.mode = args.data
    if args.list_transport_components or args.data == 'concentration':
        if bool(args.pmwin) == bool(args.modflow):
            parser.error('Transport commands require exactly one of --pmwin or --modflow')
        if args.cell and min(args.cell) < 1:
            parser.error('--cell indices are 1-based')
        try:
            from .transport_batch import run as run_transport
            return run_transport(args)
        except Exception as exc:
            print(f'pump-viewer: {exc}', file=sys.stderr)
            return 2
    if args.list_observations or args.export_observations or args.export_timeseries or args.export_timeseries_png:
        if not args.pmwin:
            parser.error('observation export requires --pmwin')
        if args.mode == 'drawdown' and not args.baseline:
            parser.error('--mode drawdown requires --baseline')
        if args.cell and min(args.cell) < 1:
            parser.error('--cell indices are 1-based')
        try:
            from .observation_batch import run
            return run(args)
        except Exception as exc:
            print(f'pump-viewer: {exc}', file=sys.stderr)
            return 2
    if args.export_particles:
        if bool(args.pmwin)==bool(args.modflow):
            parser.error('Particle export requires --pmwin or --modflow')
        if any((args.export_map,args.export_3d,args.export_section,args.section_stats,args.export_budget,args.export_budget_csv)):
            parser.error('Run particle export separately')
        if args.layer<1 or (args.particle_layers and (min(args.particle_layers)<1 or len(set(args.particle_layers))!=len(args.particle_layers))):
            parser.error('Layer numbers must be positive and unique')
        if args.particle_porosity is not None and not 0<args.particle_porosity<=1:
            parser.error('Porosity must be in (0, 1]')
        if args.mode == 'drawdown' and not args.baseline:
            parser.error('--mode drawdown requires --baseline')
        if args.particle_scenario!='pumping' and not args.particle_natural:
            parser.error('Natural scenario requires --particle-natural')
        if args.particle_seeds=='click' and (not args.particle_cell or min(args.particle_cell)<1):
            parser.error('Click seed requires --particle-cell L R C (1-based)')
        try:
            from .ui.particle_batch import run
            return run(args)
        except Exception as exc:
            print(f'pump-viewer: {exc}', file=sys.stderr)
            return 2
    if args.export_budget or args.export_budget_csv:
        if bool(args.pmwin)==bool(args.modflow):
            parser.error('Budget export requires --pmwin or --modflow')
        if any(v is not None and v<1 for v in (args.budget_step,args.budget_period,args.budget_zone,args.budget_layer)):
            parser.error('Step, period, layer and zone numbers must be positive')
        if args.export_map or args.export_3d or args.export_section or args.section_stats:
            parser.error('Run budget export separately from map/3D/section')
        try:
            from .io.budget.batch import run
            return run(args)
        except Exception as exc:
            print(f'pump-viewer: {exc}', file=sys.stderr)
            return 2
    # Old --scale manual/global still works for section-only commands; explicit
    # --section-scale takes precedence except map/block options remain independent.
    if args.section_scale is None:
        args.section_scale = 'manual' if args.scale=='manual' else ('legacy' if args.scale=='global' else 'robust')
    if not 0 < args.section_percentile <= 100:
        parser.error('--section-percentile must be within (0, 100]')
    if args.section_layers is not None:
        if min(args.section_layers)<1 or len(set(args.section_layers))!=len(args.section_layers):
            parser.error('--section-layers: unique positive layer numbers required')
        args.section_layers = tuple(k-1 for k in args.section_layers)
    exporting = bool(args.export_map or args.export_3d or args.export_section)
    section_line = any(v is not None for v in (args.section_row,args.section_column,args.section_segment))
    if args.pmwin and args.modflow:
        parser.error('Cannot specify both --pmwin and --modflow')
    selected = args.pmwin or args.modflow
    if args.baseline and not selected:
        parser.error('--baseline requires --pmwin or --modflow')
    if (exporting or args.section_stats) and not selected:
        parser.error('PNG exports require --pmwin or --modflow')
    if (args.export_section or args.section_stats) and not section_line:
        parser.error('--export-section requires --section-row, --section-column or --section-segment')
    if section_line and not (args.export_section or args.section_stats):
        parser.error('Line options require --export-section')
    if any(v is not None and v < 1 for v in (args.section_row,args.section_column)):
        parser.error('Row or column number must be positive')
    if args.section_segment is not None and not all(math.isfinite(v) for v in args.section_segment):
        parser.error('Section coordinates must be finite')
    if args.ve is not None and not 0.1 <= args.ve <= 30.:
        parser.error('--ve must be in range 0.1..30')
    section_manual = bool(args.export_section and args.section_scale=='manual')
    if (section_manual or args.scale == 'manual') and any(v is not None and not math.isfinite(v) for v in (args.vmin,args.vmax)):
        parser.error('Scale limits must be finite')
    if args.layer < 1 or args.export_timeout <= 0:
        parser.error('--layer and --export-timeout must be positive')
    if args.contour_step is not None and (not math.isfinite(args.contour_step) or args.contour_step <= 0):
        parser.error('--contour-step must be positive')
    if args.mode == 'drawdown' and selected and not args.baseline:
        parser.error('--mode drawdown requires --baseline')
    if (args.scale == 'manual' or section_manual) and (args.vmin is None or args.vmax is None):
        parser.error('--scale manual requires both --vmin and --vmax')
    if args.scale != 'manual' and not section_manual and (args.vmin is not None or args.vmax is not None):
        parser.error('--vmin/--vmax are only valid with --scale manual')
    if not (0 < args.robust_pctl <= 100):
        parser.error('--robust-pctl must be within (0, 100]')
    contour_step = args.contour_step
    if contour_step is None:
        contour_step = 0.5 if args.mode == 'drawdown' else 1.0

    if args.section_stats and (args.export_map or args.export_3d):
        parser.error('--section-stats cannot be combined with map/3D exports')
    if (args.export_section or args.section_stats) and not (args.export_map or args.export_3d):
        try:
            return _batch_section(args, contour_step)
        except Exception as exc:
            print(f'pump-viewer: {exc}', file=sys.stderr)
            return 2

    # Map and block exports use a plain PyVista off-screen renderer. This path
    # intentionally does not instantiate QApplication or QVTKRenderWindowInteractor.
    if args.export_map or args.export_3d:
        try:
            from .ui.offscreen_export import run as run_offscreen_export
            code = run_offscreen_export(args, contour_step=contour_step)
            if code != 0:
                return code
            if args.export_section:
                return _batch_section(args, contour_step)
            return 0
        except Exception as exc:
            print(f'pump-viewer: {exc}', file=sys.stderr)
            return 2

    from PySide6.QtWidgets import QApplication
    from PySide6.QtCore import QTimer
    import pyvista as pv
    from .ui.model import open_scenario, open_modflow_scenario
    from .ui.main_window import MainWindow
    app = QApplication.instance() or QApplication(sys.argv[:1])
    pv.OFF_SCREEN = (os.environ.get('QT_QPA_PLATFORM') == 'offscreen')
    window = None
    try:
        if args.pmwin:
            # Use exactly the same guided startup path as File / drag-and-drop.
            # Paint the empty shell before opening the large binary files.
            from .ui.model import FIRST_SAVED_REFERENCE
            window = MainWindow()
            window.show()
            app.processEvents()
            opened = window.open_pmwin_folder(args.pmwin, args.baseline or FIRST_SAVED_REFERENCE,
                initial_mode=args.mode, initial_layer=args.layer-1, initial_totim=args.totim,
                budget_zones=args.budget_zones, raise_errors=True)
            if not opened:
                window.close()
                return 0
        elif selected:
            from .ui.background import load_scenario
            result=load_scenario(None,lambda: open_modflow_scenario(args.modflow,args.baseline))
            if result is None: return 0
            pump,base,mapping=result
            if args.layer > pump.grid.nlay:
                raise ValueError(f'Layer {args.layer} outside 1..{pump.grid.nlay}')
            index = _time_index(pump.heads.time_axis, args.totim)
            window = MainWindow(pump, base, mapping, initial_mode=args.mode,
                                initial_layer=args.layer - 1, initial_time_index=index)
            window.source_args = dict(pmwin=args.pmwin, modflow=args.modflow, baseline=args.baseline)
            window.baseline_path = args.baseline
            if args.budget_zones:
                window.budget_panel.bind(pump, args.budget_zones)
        else:
            window = MainWindow()
        if args.gui_smoke:
            from .ui.gui_smoke import run as run_gui_smoke
            return run_gui_smoke(app, window, args.gui_smoke, export_cancel=not args.gui_smoke_no_export, extra_dialogs=args.gui_smoke_dialogs)
        if not exporting:
            window.show()
            return app.exec()
        window.budget_dock.hide()
        if args.export_section:
            window.set_section_line(_section_line_from_args(args))
            window.section_panel.cell_grid.setChecked(args.section_cell_grid)
        else:
            # Preserve legacy batch images: no implicit section overlay.
            window.section_dock.hide()
            for name in ('section_line', 'section_start'):
                actor = window.map_plot.actors.get(name)
                if actor is not None:
                    actor.SetVisibility(False)
        if args.ve is not None:
            window.ve_spin.setValue(args.ve)
        window.layer_box.setCurrentIndex(args.layer - 1)
        window.mode_box.setCurrentIndex(1 if args.mode == 'drawdown' else 0)
        window.contour_step.setValue(contour_step)
        if args.mode == 'drawdown':
            window.scale_box.setCurrentIndex(window.scale_box.findData(args.scale))
            window.percentile_spin.setValue(float(args.robust_pctl))
            if args.scale == 'manual' or section_manual:
                window.vmin_spin.setValue(float(args.vmin))
                window.vmax_spin.setValue(float(args.vmax))
        if args.export_section:
            window.configure_section_scale(args.section_scale,args.section_percentile,args.section_layers)
        window.slider.setValue(index)
        window.request_frame(index)
        window.show()
        done = {'code': None, 'message': None}

        def check_ready():
            if done['code'] is not None:
                return
            if (window.bundle is None or window.bundle.time_index != index or
                    window.state.displayed_time_index != index):
                return
            if args.mode == 'head':
                if window._head_ranges is None:
                    return
            elif window.state.drawdown_range is None:
                return
            if args.export_section and not window.section_panel.canvas.ready:
                return
            try:
                if args.export_section:
                    window.export_png(args.export_section, 'section')
                if args.export_map:
                    window.export_png(args.export_map, 'map')
                if args.export_3d:
                    window.export_png(args.export_3d, 'block')
                done['code'] = 0
            except Exception as exc:
                done['code'] = 2
                done['message'] = str(exc)
            app.quit()

        timer = QTimer(window)
        timer.setInterval(40)
        timer.timeout.connect(check_ready)
        timer.start()
        watchdog = QTimer(window)
        watchdog.setSingleShot(True)

        def on_timeout():
            done['code'] = 2
            done['message'] = 'batch export timed out waiting for frame/scale (verify OpenGL context or use xvfb-run)'
            app.quit()

        watchdog.timeout.connect(on_timeout)
        watchdog.start(int(args.export_timeout * 1000))
        QTimer.singleShot(0, check_ready)
        app.exec()
        if done['code'] != 0:
            raise RuntimeError(done['message'] or 'application closed before export completed')
        return 0
    except Exception as exc:
        if args.pmwin and window is not None:
            window.close()
        print(f'pump-viewer: {exc}', file=sys.stderr)
        return 2
    finally:
        if exporting and window is not None:
            window.close()
