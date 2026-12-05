"""Separate CLI namespace preserves legacy export and GUI options."""
import argparse
import json
import sys


def main(argv=None):
    p=argparse.ArgumentParser(prog='pump-viewer compare')
    p.add_argument('--disv',action='store_true',help='Use native DISV polygon engine')
    p.add_argument('--baseline-time',type=float,help='DISV reference TOTIM (both references)')
    p.add_argument('--a',required=True); p.add_argument('--b',required=True)
    p.add_argument('--kind',choices=['head','drawdown','concentration'],default='head')
    p.add_argument('--totim',type=float,required=True); p.add_argument('--layer',type=int,default=1)
    p.add_argument('--component'); p.add_argument('--baseline-a'); p.add_argument('--baseline-b')
    group=p.add_mutually_exclusive_group(required=True); group.add_argument('--export-map'); group.add_argument('--gui',action='store_true')
    args=p.parse_args(argv)
    if args.disv:
        from .disv_cli import main as disv_main
        cmd=['--modflow',args.a,'--compare',args.b,'--kind',args.kind,'--totim',str(args.totim),'--layer',str(args.layer)]
        for flag,value in [('--component',args.component),('--baseline',args.baseline_a),('--baseline-b',args.baseline_b),('--baseline-time',args.baseline_time),('--export-map',args.export_map)]:
            if value is not None: cmd += [flag,str(value)]
        if args.gui: cmd.append('--gui')
        return disv_main(cmd)
    if args.baseline_time is not None: p.error('--baseline-time requires --disv')
    kwargs=dict(kind=args.kind,time=args.totim,layer=args.layer,component=args.component,baseline_a=args.baseline_a,baseline_b=args.baseline_b)
    try:
        if args.gui:
            from PySide6.QtWidgets import QApplication
            from .ui.scenario_compare import ComparisonDialog
            app=QApplication.instance() or QApplication([])
            dialog=ComparisonDialog(scenario_a=args.a,scenario_b=args.b,**{k: (v if v is not None else '') for k,v in kwargs.items()})
            dialog.refresh(); dialog.exec(); return 0
        from .io.modflow.scenario_compare import compare, export
        result=compare(args.a,args.b,**kwargs); export(result,args.export_map)
        print(json.dumps(result.metadata,indent=2,allow_nan=False)); return 0
    except Exception as exc:
        print(f'Comparison error: {exc}',file=sys.stderr); return 2
