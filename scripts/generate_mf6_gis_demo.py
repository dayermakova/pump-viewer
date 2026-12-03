#!/usr/bin/env python3
"""Rotated georeferenced DIS and DISV strip, analytical H=8,7,6,5 by column."""
import argparse
import json
from pathlib import Path
import shutil
import numpy as np


def generate(root, exe, *, disv=False):
    import flopy
    mf=flopy.mf6; root=Path(root).resolve(); root.mkdir(parents=True,exist_ok=False)
    sim=mf.MFSimulation(sim_name='gis-demo',sim_ws=str(root),exe_name=exe)
    mf.ModflowTdis(sim,time_units='DAYS',nper=1,perioddata=[(1.,1,1.)])
    mf.ModflowIms(sim,outer_dvclose=1e-10,inner_dvclose=1e-11,rcloserecord='1e-10 strict')
    flow=mf.ModflowGwf(sim,modelname='flow',save_flows=True)
    common=dict(length_units='METERS',nlay=1,top=10.,botm=0.,idomain=1,xorigin=1000.,yorigin=2000.,angrot=30.,crs='EPSG:3763')
    if disv:
        vertices=[(5*r+c,float(c*10),float(20-r*10)) for r in range(3) for c in range(5)]
        cells=[(4*r+c,10.*c+5,15.-10*r,4,5*r+c,5*r+c+1,5*(r+1)+c+1,5*(r+1)+c) for r in range(2) for c in range(4)]
        mf.ModflowGwfdisv(flow,ncpl=8,nvert=len(vertices),vertices=vertices,cell2d=cells,**common)
        chd=[((0,4*r+c),h) for r in range(2) for c,h in ((0,8.),(3,5.))]
    else:
        mf.ModflowGwfdis(flow,nrow=2,ncol=4,delr=10.,delc=10.,**common)
        chd=[((0,r,c),h) for r in range(2) for c,h in ((0,8.),(3,5.))]
    mf.ModflowGwfic(flow,strt=5.); mf.ModflowGwfnpf(flow,icelltype=0,k=1.)
    mf.ModflowGwfchd(flow,stress_period_data=chd)
    mf.ModflowGwfoc(flow,head_filerecord='flow.hds',budget_filerecord='flow.cbc',saverecord=[('HEAD','ALL'),('BUDGET','ALL')])
    sim.write_simulation(silent=True); ok,log=sim.run_simulation(silent=True,report=True)
    if not ok: raise RuntimeError('\n'.join(log))
    from pump_viewer.io.gis.contours import transform_xy,feature
    from pump_viewer.io.gis.formats import geojson
    xy=lambda p:transform_xy(p,1000,2000,30).tolist()
    fs=[feature('Point',xy([[5,15]])[0],{'name':'Observation well'}),feature('LineString',xy([[0,10],[40,10]]),{'name':'River'}),feature('Polygon',[xy([[0,0],[40,0],[40,20],[0,20],[0,0]])],{'name':'Boundary'})]
    geojson(root/'background.geojson',fs,'EPSG:3763')
    if not disv: np.savez(root/'baseline.npz',natural_heads=np.full((1,2,4),9.))
    (root/'expected.json').write_text(json.dumps(dict(heads=[8,7,6,5]*2,levels=[6,7],local_x=[25,15],length=20.,origin=[1000,2000,30],crs='EPSG:3763'),indent=2)+'\n')
    return root


def main():
    p=argparse.ArgumentParser(description=__doc__); p.add_argument('--output',required=True,type=Path); p.add_argument('--mf6',default='mf6'); a=p.parse_args(); exe=shutil.which(a.mf6)
    if not exe: p.error('mf6 executable not found')
    generate(a.output/'dis',exe); generate(a.output/'disv',exe,disv=True)
    print(a.output.resolve())


if __name__=='__main__': main()
