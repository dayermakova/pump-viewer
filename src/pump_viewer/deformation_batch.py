"""Headless compaction / subsidence commands (V1 stage 5): inventory, cell series CSV/PNG.

Values are read from MODFLOW IBS/SUB/SWT output only; nothing is derived from heads.
"""
from __future__ import annotations
import os
import sys


def run(args):
    from .ui.model import open_scenario
    from .io.deformation import discover_deformation, deformation_dataset, SIGN_WARNING
    from .analysis.timeseries import cell_time_series, write_series_csv
    pump, base, _mapping = open_scenario(args.pmwin, args.baseline)
    try:
        g = pump.grid
        inv = discover_deformation(args.pmwin, (g.nlay, g.nrow, g.ncol), pump.metadata.length_unit)
        if args.list_deformation_results:
            print(f'Deformation inventory of {args.pmwin}:')
            if not inv.entries:
                print('  (no IBS/SUB/SWT packages, deformation outputs or observation files)')
            for e in inv.entries:
                size = 'missing' if e.size is None else f'{e.size} B'
                print(f'  {os.path.basename(e.path):34s} {size:>12s} | {e.format} | {e.purpose} | {e.status}')
            for kind in ('compaction', 'subsidence'):
                r = getattr(inv, kind)
                if r is None:
                    print(inv.message(kind))
                else:
                    print(f'{kind}: {os.path.basename(r.path)} | {r.text} | steps {len(r.records)} | '
                          f'units {r.source_units}' + (f' | layers {list(r.layers_present)}' if kind == 'compaction' else ''))
            print('Observation points (if any) are coordinates only, not simulation results.')
        kind = args.data if args.data in ('compaction', 'subsidence') else None
        if kind is None or not (args.export_timeseries or args.export_timeseries_png):
            if kind is not None and getattr(inv, kind) is None:
                print(f'pump-viewer: {inv.message(kind)}', file=sys.stderr)
                return 3
            return 0
        res = getattr(inv, kind)
        if res is None:
            print(f'pump-viewer: {inv.message(kind)}; no {kind} file written', file=sys.stderr)
            return 3
        if not args.cell:
            raise ValueError(f'--data {kind} --export-timeseries needs --cell L R C (L ignored for subsidence)')
        k, i, j = (v - 1 for v in args.cell)
        if kind == 'subsidence':
            k = 0
        ds = deformation_dataset(pump, res, args.units)
        try:
            series = cell_time_series(ds, k, i, j, mode=kind)
            if args.export_timeseries:
                write_series_csv(args.export_timeseries, series)
                print(f'wrote {args.export_timeseries}')
            if args.export_timeseries_png:
                os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
                from PySide6.QtWidgets import QApplication
                from .ui.observation_panel import render_series_png
                app = QApplication.instance() or QApplication(sys.argv[:1])
                where = 'land surface' if kind == 'subsidence' else f'L{k + 1}'
                render_series_png(args.export_timeseries_png,
                                  title=f'Cell {where} R{i + 1} C{j + 1} | {kind.capitalize()}, {series.units}',
                                  subtitle=f'{series.n_valid} of {len(series.times)} saved steps valid | {SIGN_WARNING}',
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
