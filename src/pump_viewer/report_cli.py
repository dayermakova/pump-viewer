"""PDF reports from saved model results; no Qt dependency for batch mode."""
import argparse
import json
import sys


def parser():
    p=argparse.ArgumentParser(prog='pump-viewer report')
    g=p.add_mutually_exclusive_group(required=True); g.add_argument('--modflow'); g.add_argument('--pmwin')
    p.add_argument('--disv',action='store_true'); p.add_argument('--layer',type=int,default=1); p.add_argument('--totim',type=float)
    p.add_argument('--baseline'); p.add_argument('--baseline-time',type=float); p.add_argument('--zones'); p.add_argument('--observations'); p.add_argument('--obs-output'); p.add_argument('--site'); p.add_argument('--step',type=float); p.add_argument('--section-row',type=int); p.add_argument('--section-line',type=float,nargs=4)
    p.add_argument('--georef'); p.add_argument('--crs'); p.add_argument('--overlay',action='append',default=[]); p.add_argument('--overlay-native',action='store_true')
    g=p.add_mutually_exclusive_group(required=True); g.add_argument('--output'); g.add_argument('--gui',action='store_true')
    return p


def main(argv=None):
    a=parser().parse_args(argv)
    try:
        if a.gui:
            from PySide6.QtWidgets import QApplication
            from .ui.report_dialog import ReportDialog
            app=QApplication.instance() or QApplication([]); dialog=ReportDialog(args=a); dialog.exec(); return 0
        from .io.reports.engine import generate
        print(json.dumps(generate(a),indent=2,allow_nan=False)); return 0
    except Exception as e:
        print(f'Report error: {e}',file=sys.stderr); return 2
