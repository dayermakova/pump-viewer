"""CLI diagnostics for saved results."""
import argparse
import json
from pathlib import Path
import sys


def parser():
    p=argparse.ArgumentParser(prog='pump-viewer diagnose'); g=p.add_mutually_exclusive_group(required=True); g.add_argument('--modflow'); g.add_argument('--pmwin')
    p.add_argument('--disv',action='store_true'); p.add_argument('--totim',type=float); p.add_argument('--layer',type=int,default=1)
    p.add_argument('--gradient',type=float,default=1.); p.add_argument('--discrepancy',type=float,default=1.); p.add_argument('--outer',type=float,default=.001)
    p.add_argument('--georef'); p.add_argument('--hdry',type=float); p.add_argument('--hnoflo',type=float)
    p.add_argument('--listing',action='append',default=[]); p.add_argument('--ims-csv',action='append',default=[])
    p.add_argument('--output'); p.add_argument('--map'); p.add_argument('--gui',action='store_true'); return p


def evaluate_args(a):
    from .io.diagnostics.engine import evaluate
    return evaluate(a.modflow or a.pmwin,pmwin=bool(a.pmwin),disv=a.disv,time=a.totim,layer=a.layer,gradient=a.gradient,discrepancy=a.discrepancy,outer=a.outer,listing=a.listing,ims_csv=a.ims_csv,hdry_override=getattr(a,'hdry',None),hnoflo_override=getattr(a,'hnoflo',None),georef=getattr(a,'georef',None))


def main(argv=None):
    a=parser().parse_args(argv)
    try:
        if a.gui:
            from PySide6.QtWidgets import QApplication
            from .ui.diagnostics_dialog import DiagnosticsDialog
            app=QApplication.instance() or QApplication([]); dialog=DiagnosticsDialog(args=a); dialog.exec(); return 0
        result=evaluate_args(a); raw=json.dumps(result[0],indent=2,allow_nan=False)
        for name in (a.output,a.map):
            if name and Path(name).exists(): raise ValueError('Output exists; choose a new path: '+name)
        if a.output and a.map and Path(a.output).resolve()==Path(a.map).resolve(): raise ValueError('JSON and PNG paths must differ')
        if a.output: Path(a.output).write_text(raw+'\n',encoding='utf-8')
        else: print(raw)
        if a.map:
            from .io.diagnostics.engine import figure
            from matplotlib.backends.backend_agg import FigureCanvasAgg
            f=figure(result); FigureCanvasAgg(f).print_png(a.map); f.clear()
        return 0
    except Exception as e:
        print('Diagnostics error: '+str(e),file=sys.stderr); return 2
