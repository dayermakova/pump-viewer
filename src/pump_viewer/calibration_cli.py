"""Calibration CLI namespace."""
import argparse
import json
import sys


def main(argv=None):
    p=argparse.ArgumentParser(prog='pump-viewer calibrate')
    p.add_argument('--disv',action='store_true',help='Use native DISV layer,cell2d observations')
    g=p.add_mutually_exclusive_group(required=True); g.add_argument('--modflow'); g.add_argument('--pmwin')
    p.add_argument('--observations',required=True); p.add_argument('--obs-output'); p.add_argument('--totim',type=float); p.add_argument('--layer',type=int,default=1); p.add_argument('--site')
    g=p.add_mutually_exclusive_group(required=True); g.add_argument('--export'); g.add_argument('--gui',action='store_true')
    a=p.parse_args(argv)
    if a.disv:
        if a.pmwin: p.error('--disv requires --modflow')
        from .disv_cli import main as disv_main
        cmd=['--modflow',a.modflow,'--observations',a.observations,'--layer',str(a.layer)]
        for flag,value in [('--obs-output',a.obs_output),('--totim',a.totim),('--site',a.site),('--export',a.export)]:
            if value is not None: cmd += [flag,str(value)]
        if a.gui: cmd.append('--gui')
        return disv_main(cmd)
    try:
        if a.gui:
            from PySide6.QtWidgets import QApplication
            from .ui.calibration_dialog import CalibrationDialog
            app=QApplication.instance() or QApplication([])
            d=CalibrationDialog(project=a.modflow or a.pmwin,pmwin=bool(a.pmwin),observations=a.observations,obs=a.obs_output or '',time=a.totim,layer=a.layer,site=a.site or '')
            d.refresh(); d.exec(); return 0
        from .io.observations.calibration import calibrate,export
        r=calibrate(a.modflow or a.pmwin,a.observations,pmwin=bool(a.pmwin),obs=a.obs_output)
        export(r,a.export,time=a.totim,layer=a.layer,site=a.site)
        print(json.dumps(r.metadata,indent=2,allow_nan=False)); return 0
    except Exception as e:
        print(f'Calibration error: {e}',file=sys.stderr); return 2
