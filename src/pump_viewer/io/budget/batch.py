"""Standalone budget CLI path. PMWIN does not require saved heads."""
from pathlib import Path
import math
from .service import BudgetProject, period_times, model_budget_units


def load_project(args):
    if args.pmwin:
        import hashlib
        from pump_viewer.io.pmwin.discret_reader import PmwinDiscretReader
        from pump_viewer.core import TimeUnit
        root=Path(args.pmwin); d=PmwinDiscretReader().read(root/'discret.dat')
        times,deltas=period_times([(p.perlen,p.nstp,p.tsmult) for p in d.stress_periods])
        mm4=(hashlib.sha256((root/'discret.dat').read_bytes()).hexdigest()=='147e3d29d388b1c08994e7bed90b8ad555f8d0e3f87c22e534e9947388fb69b1'
             and (root/'bas.dat').is_file() and hashlib.sha256((root/'bas.dat').read_bytes()).hexdigest()=='5d79ceb496105cc8173d651e18aa841ac251c82c8fcda58304b945b26fd4684c')
        unit={0:TimeUnit.UNKNOWN,1:TimeUnit.SECONDS,2:TimeUnit.MINUTES,3:TimeUnit.HOURS,4:TimeUnit.DAYS,5:TimeUnit.YEARS}[d.itmuni]
        length='metres (project convention)' if d.lenuni==0 else ('metres (LENUNI=2)' if d.lenuni==2 else 'unknown')
        return BudgetProject(root,shape=(d.nlay,d.nrow,d.ncol),times=times,deltas=deltas,time_unit=unit,length_unit=length,mm4=mm4,zones_path=args.budget_zones)
    from pump_viewer.io.modflow.mf6_adapter import simulation_namefile, MF6Adapter
    nam = simulation_namefile(args.modflow)
    if nam is not None and nam.is_file():
        dataset = MF6Adapter(nam).load()
        try:
            return BudgetProject.from_dataset(dataset, zones_path=args.budget_zones)
        finally:
            dataset.close()
    from pump_viewer.io.modflow.detector import ModelFormatDetector
    import flopy
    info=ModelFormatDetector().detect(args.modflow)
    model=flopy.modflow.Modflow.load(info.path.name,model_ws=str(info.path.parent),version=info.variant,check=False,forgive=False,verbose=False)
    if model is None: raise ValueError('FloPy did not load model')
    d=model.get_package('DIS')
    if d is None or any(d.laycbd.array): raise ValueError('DIS missing or LAYCBD != 0')
    times,deltas=period_times(list(zip(d.perlen.array,d.nstp.array,d.tsmult.array)))
    unit={0:'unknown',1:'seconds',2:'minutes',3:'hours',4:'days',5:'years'}[int(d.itmuni)]
    return BudgetProject(info.path.parent,shape=(int(d.nlay),int(d.nrow),int(d.ncol)),times=times,deltas=deltas,time_unit=unit,length_unit='metres (LENUNI=2)' if int(d.lenuni)==2 else 'unknown',nam=info.path,zones_path=args.budget_zones,budget_units=model_budget_units(model))


def run(args):
    import os,sys
    project=load_project(args)
    keys=project.keys
    if args.budget_step is not None: keys=tuple(k for k in keys if k==(args.budget_step-1,args.budget_period-1))
    if args.totim is not None: keys=tuple(k for k in keys if project.totim(k) is not None and math.isclose(project.totim(k),args.totim,rel_tol=1e-7,abs_tol=1e-7))
    if not keys: raise ValueError('Requested budget step unavailable: '+'; '.join(project.errors))
    if (args.totim is not None or args.budget_step is not None) and len(keys)!=1: raise ValueError('Ambiguous budget step')
    key=keys[0]
    scope,num=('layer',args.budget_layer-1) if args.budget_layer is not None else (('zone',args.budget_zone) if args.budget_zone is not None else ('domain',None))
    os.environ.setdefault('QT_QPA_PLATFORM','offscreen')
    from .export import export_csv
    if args.export_budget_csv: export_csv(project,key,args.export_budget_csv,scope,num,args.budget_quantity)
    if args.export_budget:
        from PySide6.QtWidgets import QApplication
        from pump_viewer.ui.budget_panel import export_png
        app=QApplication.instance() or QApplication(sys.argv[:1])
        export_png(project,key,args.export_budget,scope,num,args.budget_quantity,args.budget_view)
    return 0
