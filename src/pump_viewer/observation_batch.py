"""Headless observation / cell time-series CLI (Stage 2). No Qt window, no VTK."""
from __future__ import annotations
import csv
import os
import sys
import numpy as np


def _points_csv(path, files):
    with open(path, 'w', newline='', encoding='utf-8') as fh:
        fh.write('# Pump Viewer observation points | layer/row/column are 1-based | x,y local model metres\n')
        w = csv.writer(fh)
        w.writerow(['id', 'name', 'kind', 'layer', 'row', 'column', 'x', 'y', 'world_x', 'world_y',
                    'n_observed', 'source'])
        for f in files:
            for p in f.points:
                wx, wy = p.metadata.get('world_xy', (np.nan, np.nan))
                w.writerow([p.id, p.name, p.kind, '' if p.layer is None else p.layer + 1,
                            '' if p.row is None else p.row + 1, '' if p.column is None else p.column + 1,
                            f'{p.x:.3f}', f'{p.y:.3f}', f'{wx:.3f}', f'{wy:.3f}',
                            int(np.isfinite(np.asarray(p.observed, float)).sum()), p.source])


def run(args):
    from .ui.model import open_scenario
    from .io.observations import load_pmwin_observations
    from .analysis.timeseries import cell_time_series, write_series_csv, match_pairs, fit_metrics
    if not args.pmwin:
        raise ValueError('observations need --pmwin (PMWIN observation files)')
    pump, base, mapping = open_scenario(args.pmwin, args.baseline)
    try:
        files = load_pmwin_observations(args.pmwin, pump.grid)
        if args.list_observations:
            for f in files:
                name = os.path.basename(f.path) if f.path else '-'
                print(f'{f.kind:13s} {f.status:8s} points={f.n_points:4d} observed={f.n_observed_values:4d} '
                      f'bytes={f.size_bytes} file={name}' + (f' | {"; ".join(f.warnings)}' if f.warnings else ''))
        if args.export_observations:
            _points_csv(args.export_observations, files)
            print(f'wrote {args.export_observations}')
        if not (args.export_timeseries or args.export_timeseries_png):
            return 0
        point = None
        if args.observation_id:
            pts = [p for f in files for p in f.points if p.id == args.observation_id or
                   (p.kind == 'head' and p.name == args.observation_id)]
            if not pts:
                raise ValueError(f'observation {args.observation_id!r} not found')
            point = pts[0]
            if not point.inside or point.layer is None:
                raise ValueError(f'observation {point.id} has no model cell')
            k, i, j = point.layer, point.row, point.column
        elif args.cell:
            k, i, j = (v - 1 for v in args.cell)
        else:
            raise ValueError('--export-timeseries needs --cell L R C or --observation-id ID')
        mode = args.mode
        series = cell_time_series(pump, k, i, j, mode=mode, baseline=base, mapping=mapping)
        obs = (point.times, point.observed) if point is not None and point.has_observed else (None, None)
        if args.export_timeseries:
            write_series_csv(args.export_timeseries, series, *obs)
            print(f'wrote {args.export_timeseries}')
        if obs[0] is not None:
            m = fit_metrics(match_pairs(series.times, series.values, *obs))
            print(f"metrics: RMSE={m['rmse']} MAE={m['mae']} Bias={m['bias']} N={m['n']}")
        elif point is not None:
            print('metrics: unavailable (no observed values in source)')
        if args.export_timeseries_png:
            os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
            # QApplication (not QGuiApplication): an in-process caller may later need widgets.
            from PySide6.QtWidgets import QApplication
            from .ui.observation_panel import render_series_png
            app = QApplication.instance() or QApplication(sys.argv[:1])
            title = (f'{point.name} | {point.kind} | ' if point else 'Cell ') + \
                    f'L{k + 1} R{i + 1} C{j + 1} | {"Δh" if mode == "drawdown" else "Head"}'
            sub = f'{series.n_valid} of {len(series.times)} stored steps valid | {os.path.basename(args.pmwin.rstrip("/"))}'
            totim = None
            if args.totim is not None:
                totim = float(args.totim)
            render_series_png(args.export_timeseries_png, title=title, subtitle=sub, series=series,
                              observed=obs if obs[0] is not None else None, totim=totim)
            print(f'wrote {args.export_timeseries_png}')
            del app
        return 0
    finally:
        pump.close()
        if base is not None:
            base.close()
