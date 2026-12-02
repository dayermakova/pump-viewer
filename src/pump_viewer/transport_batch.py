"""Headless MT3DMS commands (V1 stage 4): list components, concentration series CSV/PNG."""
from __future__ import annotations
import os
import sys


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
        if not (args.export_timeseries or args.export_timeseries_png):
            return 0 if (inv.found or args.list_transport_components) else 3
        if not inv.found:
            print(f'pump-viewer: {RESULTS_NOT_FOUND}; no concentration file written', file=sys.stderr)
            return 3
        comp = inv.components[0] if not args.component else next(
            (c for c in inv.components if c.id == args.component), None)
        if comp is None:
            print(f'pump-viewer: component {args.component!r} not found; available: '
                  + ', '.join(c.id for c in inv.components), file=sys.stderr)
            return 2
        if not args.cell:
            raise ValueError('--data concentration --export-timeseries needs --cell L R C')
        k, i, j = (v - 1 for v in args.cell)
        ds = component_dataset(pump, comp)
        try:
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
            ds.heads.close()
        return 0
    finally:
        pump.close()
        if base is not None:
            base.close()
