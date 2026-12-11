"""Headless VTK export subcommand; reuses the established scenario loaders."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

from .export.vtk_spec import VTKExportSpec, VTKTimeSelection, validate_cli_options, estimate_peak_ram


def main(argv=None):
    parser = argparse.ArgumentParser(prog='pump-viewer vtk-export',
        description='Export structured MODFLOW results to a new VTU/PVD time-series directory (no rendering).')
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument('--pmwin', metavar='DIR')
    source.add_argument('--modflow', metavar='NAM_OR_DIR')
    parser.add_argument('--baseline', help='External NPZ natural_heads / single-state HEAD or @first-saved, @strt, @saved:INDEX:TOTIM, @steady:INDEX:TOTIM')
    parser.add_argument('--output', type=Path, required=True, help='New directory; existing parent required')
    parser.add_argument('--fields', nargs='+', choices=('head', 'drawdown'), help='Default: head; both with --baseline')
    parser.add_argument('--layers', type=int, nargs='+', help='One-based layers; default: all')
    parser.add_argument('--totim', type=float, help='One exact saved TOTIM')
    parser.add_argument('--index', type=int, help='Zero-based saved state index')
    parser.add_argument('--hdry', type=float, help='Explicit verified dry marker for PMWIN')
    parser.add_argument('--start-totim', type=float, help='Inclusive range start')
    parser.add_argument('--end-totim', type=float, help='Inclusive range end')
    parser.add_argument('--stride', type=int, default=1, help='Every Nth selected saved state')
    parser.add_argument('--encoding', choices=('binary','ascii'), default='binary')
    parser.add_argument('--compression', choices=('zlib','none'), help='Default ZLIB for binary, none for ASCII')
    args = parser.parse_args(argv)
    fields = tuple(args.fields or (('head','drawdown') if args.baseline is not None else ('head',)))
    if 'drawdown' in fields and args.baseline is None:
        parser.error('drawdown requires --baseline (explicit reference)')
    compression = args.compression or ('zlib' if args.encoding == 'binary' else 'none')
    spec = VTKExportSpec(args.output, fields,
        VTKTimeSelection(args.start_totim, args.end_totim, args.stride, args.totim, args.index),
        None if args.layers is None else tuple(args.layers), args.encoding, compression)
    try:
        validate_cli_options(spec)
        if not (args.pmwin if args.pmwin is not None else args.modflow):
            raise ValueError('Source path must not be empty.')
        if args.baseline == '':
            raise ValueError('Reference must not be empty.')
        if args.hdry is not None and not __import__('math').isfinite(args.hdry):
            raise ValueError('--hdry must be finite.')
        if args.hdry is not None and args.pmwin is None:
            raise ValueError('--hdry is only supported with --pmwin.')
    except (ValueError, OSError) as exc:
        parser.error(str(exc))
    pump = base = None
    try:
        # ui.model is an existing numerical scenario adapter, with no Qt imports.
        from .ui.model import open_scenario, open_modflow_scenario
        from .export.vtk_timeseries import export_vtk_timeseries
        pump, base, mapping = (open_scenario(args.pmwin, args.baseline if 'drawdown' in fields else None, hdry=args.hdry) if args.pmwin is not None
                               else open_modflow_scenario(args.modflow, args.baseline if 'drawdown' in fields else None))
        print(f"Estimated extra peak RAM: {estimate_peak_ram(pump, spec)/1024**3:.2f} GiB; output contains original scientific data.", file=sys.stderr)
        def progress(p):
            if p.stage == 'Saved frame written' or p.stage.startswith(('Preparing','Publishing','Building','Validating')):
                print(f'{p.completed}/{p.total} | {p.stage} | TOTIM {p.totim} | {p.bytes_written} bytes',
                      file=sys.stderr, flush=True)
        result = export_vtk_timeseries(pump, spec, baseline=base, mapping=mapping, progress=progress)
        print(json.dumps({'pvd': str(result.pvd), 'metadata': str(result.metadata),
            'frames': result.frame_count, 'cells': result.cell_count,
            'bytes': result.bytes_written, 'elapsed_seconds': result.elapsed}, indent=2))
        return 0
    except KeyboardInterrupt:
        print('VTK export cancelled.', file=sys.stderr)
        return 130
    except Exception as exc:
        print(f'VTK export failed: {exc}', file=sys.stderr)
        return 2
    finally:
        for source in (base, pump):
            if source is not None:
                try:
                    source.close()
                except Exception as exc:
                    print(f'Warning: source cleanup failed: {exc}', file=sys.stderr)
