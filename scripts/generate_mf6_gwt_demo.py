#!/usr/bin/env python3
"""Synthetic coupled flow/solute plume, SI length and days, arbitrary mass units."""
import argparse
from pathlib import Path
import shutil
import numpy as np


def build_case(folder, exe='mf6', *, injection_concentration=100.):
    import flopy
    mf = flopy.mf6
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=False)
    sim = mf.MFSimulation(sim_name='plume', sim_ws=str(folder), exe_name=exe)
    mf.ModflowTdis(sim, time_units='DAYS', nper=1, perioddata=[(100., 20, 1.)])
    domain = np.ones((2, 10, 20), dtype=int)
    domain[:, 0, 5] = 0
    dis = dict(length_units='METERS', nlay=2, nrow=10, ncol=20, delr=10., delc=10., top=20., botm=[10., 0.], idomain=domain)
    gwf = mf.ModflowGwf(sim, modelname='flow', save_flows=True)
    ims = mf.ModflowIms(sim, filename='flow.ims', outer_dvclose=1e-9, inner_dvclose=1e-10)
    sim.register_ims_package(ims, [gwf.name])
    mf.ModflowGwfdis(gwf, **dis)
    mf.ModflowGwfic(gwf, strt=15.)
    mf.ModflowGwfnpf(gwf, icelltype=0, k=10., save_specific_discharge=True)
    mf.ModflowGwfchd(gwf, pname='CHD-1', auxiliary=['CONCENTRATION'], stress_period_data=[((k,r,c), h,0.) for k in range(2) for r in range(10) for c,h in ((0,16.),(19,14.))])
    mf.ModflowGwfwel(gwf, pname='WEL-1', auxiliary=['CONCENTRATION'], stress_period_data=[((0,5,3), 10., float(injection_concentration))])
    mf.ModflowGwfoc(gwf, head_filerecord='flow.hds', budget_filerecord='flow.cbc', saverecord=[('HEAD','ALL'),('BUDGET','ALL')])
    gwt = mf.ModflowGwt(sim, modelname='solute', save_flows=True)
    ims = mf.ModflowIms(sim, filename='solute.ims', outer_dvclose=1e-9, inner_dvclose=1e-10, linear_acceleration='BICGSTAB')
    sim.register_ims_package(ims, [gwt.name])
    mf.ModflowGwtdis(gwt, **dis)
    mf.ModflowGwtic(gwt, strt=0.)
    mf.ModflowGwtadv(gwt, scheme='UPSTREAM')
    mf.ModflowGwtdsp(gwt, alh=5., ath1=0.5)
    mf.ModflowGwtmst(gwt, porosity=0.3)
    mf.ModflowGwtssm(gwt, sources=[('CHD-1','AUX','CONCENTRATION'),('WEL-1','AUX','CONCENTRATION')])
    mf.ModflowGwtoc(gwt, concentration_filerecord='solute.ucn', budget_filerecord='solute.cbc', saverecord=[('CONCENTRATION','ALL'),('BUDGET','ALL')])
    mf.ModflowGwfgwt(sim, exgtype='GWF6-GWT6', exgmnamea=gwf.name, exgmnameb=gwt.name)
    sim.write_simulation(silent=True)
    return sim


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--output', type=Path, required=True)
    p.add_argument('--mf6', default='mf6')
    args = p.parse_args()
    exe = shutil.which(args.mf6)
    if not exe:
        p.error('mf6 executable not found')
    sim = build_case(args.output.resolve(), exe)
    ok, log = sim.run_simulation(silent=True, report=True)
    if not ok:
        raise SystemExit('\n'.join(log))
    print(args.output.resolve() / 'mfsim.nam')


if __name__ == '__main__':
    main()
