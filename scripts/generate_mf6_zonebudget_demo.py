#!/usr/bin/env python3
"""Analytic 4-cell confined flow: K=1, area=10, dx=10, gradient=1/10; Q=1 m³/day."""
import argparse
import csv
from pathlib import Path
import shutil
import numpy as np
import flopy


def generate(folder,exe):
    folder=Path(folder).resolve(); folder.mkdir(parents=True,exist_ok=False)
    mf=flopy.mf6
    sim=mf.MFSimulation(sim_name='zones',sim_ws=str(folder),exe_name=exe)
    mf.ModflowTdis(sim,time_units='DAYS',nper=1,perioddata=[(1.,1,1.)])
    mf.ModflowIms(sim,outer_dvclose=1e-10,inner_dvclose=1e-11,rcloserecord='1e-10 strict')
    gwf=mf.ModflowGwf(sim,modelname='zones',save_flows=True)
    mf.ModflowGwfdis(gwf,length_units='METERS',nlay=1,nrow=1,ncol=4,delr=10.,delc=1.,top=10.,botm=0.,idomain=1)
    mf.ModflowGwfnpf(gwf,icelltype=0,k=1.,save_specific_discharge=True)
    mf.ModflowGwfic(gwf,strt=5.)
    mf.ModflowGwfchd(gwf,stress_period_data=[((0,0,0),8.),((0,0,3),5.)])
    mf.ModflowGwfoc(gwf,head_filerecord='zones.hds',budget_filerecord='zones.cbc',saverecord=[('HEAD','ALL'),('BUDGET','ALL')],printrecord=[('BUDGET','ALL')])
    sim.write_simulation(silent=True); ok,lines=sim.run_simulation(silent=True,report=True)
    if not ok: raise RuntimeError('\n'.join(lines))
    a=np.array([[[1,1,2,2]]],dtype=np.int32); np.save(folder/'zones.npy',a)
    with (folder/'zones.csv').open('w',newline='') as f:
        w=csv.writer(f); w.writerow(['layer','row','column','zone']); w.writerows((1,1,c+1,int(z)) for c,z in enumerate(a.ravel()))
    return folder


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__); p.add_argument('--output',required=True); p.add_argument('--mf6',default='mf6'); a=p.parse_args()
    exe=shutil.which(a.mf6)
    if not exe: p.error('mf6 executable not found')
    print(generate(a.output,exe))
