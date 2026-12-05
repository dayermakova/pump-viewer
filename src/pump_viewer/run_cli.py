"""Explicit solver selection, copied-model execution, and optional result opening."""
import argparse
import json
import sys
from .io.runner.engine import plan, run, open_results


def main(argv=None):
    p=argparse.ArgumentParser(prog='pump-viewer run')
    src=p.add_mutually_exclusive_group(); src.add_argument('--modflow',help='MF6 mfsim.nam / MF2005 .nam or directory'); src.add_argument('--pmwin',help='Directory with runnable exported MODFLOW-2005 NAM')
    p.add_argument('--namefile',help='Explicit NAM basename if a directory is supplied'); p.add_argument('--exe',help='Trusted local solver executable'); p.add_argument('--work-root',help='Parent of fresh run directory, outside source project')
    p.add_argument('--open',action='store_true',help='Open only successful fresh results in a separate viewer'); p.add_argument('--gui',action='store_true')
    a=p.parse_args(argv)
    if a.gui:
        from PySide6.QtWidgets import QApplication
        from .ui.run_dialog import RunDialog
        app=QApplication.instance() or QApplication(sys.argv[:1]); d=RunDialog(args=a); d.exec(); return 0
    if not (a.modflow or a.pmwin): p.error('Choose --modflow or --pmwin, or use --gui')
    try:
        spec=plan(a.modflow or a.pmwin,a.exe,pmwin=bool(a.pmwin),namefile=a.namefile)
        result=run(spec,work_root=a.work_root,on_log=lambda line:print(line,flush=True),on_progress=lambda msg:print('[runner] '+msg,file=sys.stderr,flush=True))
        print(json.dumps({k:v for k,v in result.items() if k!='diagnostics'},indent=2),flush=True)
        if result['status']=='cancelled': return 130
        if result['status']!='success': return 2
        if a.open: open_results(result)
        return 0
    except KeyboardInterrupt: return 130
    except Exception as exc:
        print('Run error: '+str(exc),file=sys.stderr); return 2
