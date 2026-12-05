#!/usr/bin/env python3
"""Generate deterministic native-format MP7 fixtures; optionally run real MF6/MP7."""
import argparse
import shutil
from pathlib import Path


def synthetic(folder):
    folder=Path(folder); folder.mkdir(parents=True,exist_ok=False)
    lines=['MODPATH_PATHLINE_FILE         7','END HEADER']; ends=['MODPATH_ENDPOINT_FILE         7','1 3 3 3 0.0','0 0 3 0 0 0','2','PG1','PG2','END HEADER']; series=['MODPATH_TIMESERIES_FILE         7','END HEADER']
    for seq,g,p,travel,y,last in [(1,1,1,10,0.25,4),(2,1,2,20,0.75,4),(3,2,1,30,0.5,3)]:
        lines.append(f'{seq} {g} {p} 3')
        for i,(node,x,t) in enumerate([(1,5,0),(2,15,travel/2),(last,35 if last==4 else 25,travel)]):
            z=5-i
            lines.append(f'{node} {x} {y} {z} {t} .5 .5 .5 1 1 1')
            series.append(f'{i+1} 1 {t} {seq} {g} {p} {node} .5 .5 .5 {x} {y} {z} 1')
        x=35 if last==4 else 25
        ends.append(f'{seq} {g} {p} 2 0 {travel} 1 1 .5 .5 .5 5 {y} 5 1 0 {last} 1 .5 .5 .5 {x} {y} 3 1 0')
    for name,rows in [('demo.mppth',lines),('demo.mpend',ends),('demo.timeseries',series)]: (folder/name).write_text('\n'.join(rows)+'\n',encoding='ascii')
    return folder


def real(folder,mf6,mp7):
    import flopy
    # Confined 4-cell strip with a real extraction well at node 4.
    folder=Path(folder).resolve(); folder.mkdir(parents=True,exist_ok=False)
    mf=flopy.mf6
    sim=mf.MFSimulation(sim_name='capture',sim_ws=str(folder),exe_name=mf6)
    mf.ModflowTdis(sim,time_units='DAYS',nper=1,perioddata=[(120.,1,1.)])
    mf.ModflowIms(sim,outer_dvclose=1e-10,inner_dvclose=1e-11,rcloserecord='1e-10 strict')
    flow=mf.ModflowGwf(sim,modelname='flow',save_flows=True)
    mf.ModflowGwfdis(flow,length_units='METERS',nlay=1,nrow=1,ncol=4,delr=10.,delc=1.,top=10.,botm=0.,idomain=1)
    mf.ModflowGwfnpf(flow,icelltype=0,k=1.,save_specific_discharge=True)
    mf.ModflowGwfic(flow,strt=8.)
    mf.ModflowGwfchd(flow,stress_period_data=[((0,0,0),8.)])
    mf.ModflowGwfwel(flow,stress_period_data=[((0,0,3),-1.)],save_flows=True)
    mf.ModflowGwfoc(flow,head_filerecord='flow.hds',budget_filerecord='flow.cbc',saverecord=[('HEAD','ALL'),('BUDGET','ALL')])
    sim.write_simulation(silent=True); ok,log=sim.run_simulation(silent=True,report=True)
    if not ok: raise RuntimeError('\n'.join(log))
    mp=flopy.modpath.Modpath7.create_mp7(modelname='tracking',flowmodel=flow,exe_name=mp7,model_ws=str(folder),nodes=[1,2],porosity=.3,trackdir='forward')
    mp.write_input(); ok,log=mp.run_model(silent=False,report=True)
    if not ok: raise RuntimeError('\n'.join(log))
    return folder


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__); p.add_argument('--output',required=True); p.add_argument('--mf6',default='mf6'); p.add_argument('--mp7',default='mp7'); p.add_argument('--synthetic-only',action='store_true'); a=p.parse_args()
    root=Path(a.output).resolve(); root.mkdir(parents=True,exist_ok=False); print('Synthetic:',synthetic(root/'synthetic'))
    mp=shutil.which(a.mp7) or (shutil.which('mpath7') if a.mp7=='mp7' else None)
    if mp and not a.synthetic_only:
        mf=shutil.which(a.mf6)
        if not mf: p.error('mf6 needed for real MP7 demo')
        print('Real:',real(root/'real',mf,mp))
    else: print('Real MODPATH solver skipped (mp7 unavailable or synthetic-only requested).')
