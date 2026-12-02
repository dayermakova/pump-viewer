"""Zone budget CLI namespace."""
import argparse
import json
import sys


def main(argv=None):
    p=argparse.ArgumentParser(prog='pump-viewer zonebudget')
    p.add_argument('--disv',action='store_true',help='Use native DISV layer,cell2d zones')
    g=p.add_mutually_exclusive_group(required=True); g.add_argument('--modflow'); g.add_argument('--pmwin')
    p.add_argument('--zones',required=True); p.add_argument('--grb'); p.add_argument('--totim',type=float)
    g=p.add_mutually_exclusive_group(required=True); g.add_argument('--export'); g.add_argument('--gui',action='store_true')
    a=p.parse_args(argv)
    if a.disv:
        if a.pmwin: p.error('--disv requires --modflow')
        from .disv_cli import main as disv_main
        cmd=['--modflow',a.modflow,'--zones',a.zones]
        for flag,value in [('--grb',a.grb),('--totim',a.totim),('--export',a.export)]:
            if value is not None: cmd += [flag,str(value)]
        if a.gui: cmd.append('--gui')
        return disv_main(cmd)
    try:
        if a.gui:
            from PySide6.QtWidgets import QApplication
            from .ui.zonebudget_dialog import ZoneBudgetDialog
            app=QApplication.instance() or QApplication([])
            d=ZoneBudgetDialog(project=a.modflow or a.pmwin,pmwin=bool(a.pmwin),zones=a.zones,grb=a.grb or '',time=a.totim)
            d.refresh(); d.exec(); return 0
        from .io.budget.zonebudget import calculate,export
        result=calculate(a.modflow or a.pmwin,a.zones,pmwin=bool(a.pmwin),totim=a.totim,grb=a.grb)
        export(result,a.export); print(json.dumps(result,indent=2,allow_nan=False)); return 0
    except Exception as e:
        print(f'Zone budget error: {e}',file=sys.stderr); return 2
