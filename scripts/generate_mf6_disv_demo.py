#!/usr/bin/env python3
"""Four unequal-width convex DISV cells; two analytic flow/transport scenarios."""
import argparse
import csv
from pathlib import Path
import shutil
import numpy as np


def generate(folder,exe,left=8.,concentration=7.):
    import flopy
    mf=flopy.mf6; folder=Path(folder).resolve(); folder.mkdir(parents=True,exist_ok=False)
    x=[0.,5.,15.,25.,40.]
    vertices=[(2*i+j,v,float(j)) for i,v in enumerate(x) for j in range(2)]
    cells=[(i,(x[i]+x[i+1])/2,.5,4,2*i,2*i+1,2*i+3,2*i+2) for i in range(4)]
    dis=dict(length_units='METERS',nlay=1,ncpl=4,nvert=len(vertices),vertices=vertices,cell2d=cells,top=10.,botm=0.,idomain=1)
    sim=mf.MFSimulation(sim_name='disv-demo',sim_ws=str(folder),exe_name=exe)
    mf.ModflowTdis(sim,time_units='DAYS',nper=1,perioddata=[(1.,1,1.)])
    flow=mf.ModflowGwf(sim,modelname='flow',save_flows=True)
    ims=mf.ModflowIms(sim,filename='flow.ims',outer_dvclose=1e-10,inner_dvclose=1e-11,rcloserecord='1e-10 strict'); sim.register_ims_package(ims,[flow.name])
    mf.ModflowGwfdisv(flow,**dis); mf.ModflowGwfic(flow,strt=5.)
    mf.ModflowGwfnpf(flow,icelltype=0,k=1.,save_specific_discharge=True)
    mf.ModflowGwfchd(flow,pname='CHD-1',auxiliary=['CONCENTRATION'],stress_period_data=[((0,0),left,concentration),((0,3),5.,concentration)])
    mf.ModflowGwfoc(flow,head_filerecord='flow.hds',budget_filerecord='flow.cbc',saverecord=[('HEAD','ALL'),('BUDGET','ALL')],printrecord=[('BUDGET','ALL')])
    gwt=mf.ModflowGwt(sim,modelname='solute',save_flows=True)
    ims=mf.ModflowIms(sim,filename='solute.ims',outer_dvclose=1e-10,inner_dvclose=1e-11,linear_acceleration='BICGSTAB'); sim.register_ims_package(ims,[gwt.name])
    mf.ModflowGwtdisv(gwt,**dis); mf.ModflowGwtic(gwt,strt=concentration); mf.ModflowGwtadv(gwt,scheme='UPSTREAM'); mf.ModflowGwtmst(gwt,porosity=.3); mf.ModflowGwtssm(gwt,sources=[('CHD-1','AUX','CONCENTRATION')]); mf.ModflowGwtoc(gwt,concentration_filerecord='solute.ucn',budget_filerecord='solute.cbc',saverecord=[('CONCENTRATION','ALL'),('BUDGET','ALL')]); mf.ModflowGwfgwt(sim,exgtype='GWF6-GWT6',exgmnamea=flow.name,exgmnameb=gwt.name)
    sim.write_simulation(silent=True); ok,log=sim.run_simulation(silent=True,report=True)
    if not ok: raise RuntimeError('\n'.join(log))
    zones=np.array([[1,1,2,2]],dtype=np.int32); np.save(folder/'zones.npy',zones)
    with (folder/'zones.csv').open('w',newline='') as f:
        w=csv.writer(f); w.writerow(['layer','cell2d','zone']); w.writerows((1,i+1,int(z)) for i,z in enumerate(zones.ravel()))
    # Analytical heads (not derived from solver); deterministic residuals ±0.1/0.3 m.
    centers=np.array([2.5,10.,20.,32.5]); heads=left-(left-5.)*(centers-centers[0])/30.
    with (folder/'measurements.csv').open('w',newline='') as f:
        w=csv.writer(f); w.writerow(['id','layer','cell2d','totim','observed']); w.writerows((f'well_{i+1}',1,i+1,1.,float(h+e)) for i,(h,e) in enumerate(zip(heads,[-.1,.1,-.3,.3])))
    return folder


def generate_refined(folder,exe):
    """Coarse pentagon + two refined neighbors, two layers, one inactive cell.
    Uniform 7 m head is an independent exact solution with no sources/sinks.
    """
    import flopy
    mf=flopy.mf6; folder=Path(folder).resolve(); folder.mkdir(parents=True,exist_ok=False)
    vertices=[(0,0.,0.),(1,0.,2.),(2,2.,2.),(3,2.,1.),(4,2.,0.),(5,4.,0.),(6,4.,1.),(7,4.,2.)]
    cells=[(0,1.,1.,5,0,1,2,3,4),(1,3.,.5,4,4,3,6,5),(2,3.,1.5,4,3,2,7,6)]
    sim=mf.MFSimulation(sim_name='refined',sim_ws=str(folder),exe_name=exe)
    mf.ModflowTdis(sim,time_units='DAYS',nper=1,perioddata=[(1.,1,1.)])
    mf.ModflowIms(sim,outer_dvclose=1e-10,inner_dvclose=1e-11,rcloserecord='1e-10 strict')
    flow=mf.ModflowGwf(sim,modelname='flow',save_flows=True)
    mf.ModflowGwfdisv(flow,length_units='METERS',nlay=2,ncpl=3,nvert=8,vertices=vertices,cell2d=cells,top=10.,botm=[[5.,5.,5.],[0.,0.,0.]],idomain=[[1,1,1],[1,0,1]],xorigin=100.,yorigin=200.,angrot=0.)
    mf.ModflowGwfic(flow,strt=7.); mf.ModflowGwfnpf(flow,icelltype=0,k=1.)
    mf.ModflowGwfchd(flow,stress_period_data=[((0,0),7.),((1,0),7.)])
    mf.ModflowGwfoc(flow,head_filerecord='flow.hds',budget_filerecord='flow.cbc',saverecord=[('HEAD','ALL'),('BUDGET','ALL')])
    sim.write_simulation(silent=True); ok,log=sim.run_simulation(silent=True,report=True)
    if not ok: raise RuntimeError('\n'.join(log))
    return folder


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__); p.add_argument('--output',required=True); p.add_argument('--mf6',default='mf6'); a=p.parse_args(); exe=shutil.which(a.mf6)
    if not exe: p.error('mf6 executable not found')
    out=Path(a.output); generate(out/'a',exe); generate(out/'b',exe,left=11.,concentration=14.); generate_refined(out/'refined',exe); print(out.resolve())
