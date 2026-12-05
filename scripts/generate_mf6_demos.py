#!/usr/bin/env python3
"""Generate and optionally solve metric TWRI and transient fixtures; never overwrite existing cases."""
import argparse
from pathlib import Path
import shutil
import numpy as np
import flopy


def build_case(folder, case, exe='mf6', *, pumping=-300.):
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=False)
    mf = flopy.mf6
    sim = mf.MFSimulation(sim_name=case, sim_ws=str(folder), exe_name=exe)
    if case == 'twri':
        # USGS TWRI example physical parameters converted from feet to metres.
        # https://modflow6-examples.readthedocs.io/en/develop/_examples/ex-gwf-twri.html
        f = 0.3048
        periods = [(86400., 1, 1.)]
        shape = (5, 15, 15)
        top, bottom, spacing = 200*f, np.array([-150,-200,-300,-350,-450])*f, 5000*f
        conductivity = np.array([1e-3,1e-8,1e-4,5e-7,2e-4])*f
        icelltype = [1,0,0,0,0]
        chd = [((k,r,0),0.) for k in (0,2) for r in range(15)]
        wells = [((4,4,10),-5*f**3), ((2,3,5),-5*f**3), ((2,5,11),-5*f**3)]
        wells += [((0,r,c),-5*f**3) for r in (8,10,12) for c in (7,9,11,13)]
        drains = [((0,7,c),h*f,f*f) for c,h in enumerate((0,0,10,20,30,50,70,90,100),1)]
        recharge = 3e-8*f
        initial = 0.
        unit = 'SECONDS'
        domain = np.ones(shape,dtype=int)
    elif case == 'transient':
        periods = [(1.,1,1.),(10.,10,1.)]
        shape = (2,10,12)
        top, bottom, spacing = 30., [15.,0.], 50.
        conductivity = [10.,5.]
        icelltype = [0,0]
        chd = [((k,r,c),25.) for k in range(2) for r in range(10) for c in (0,11)]
        wells = [((0,5,6),float(pumping))]
        recharge = 0.0002
        initial = 25.
        unit = 'DAYS'
        domain = np.ones(shape,dtype=int); domain[0,0,5]=0; domain[1,0,5]=0
    else:
        raise ValueError(case)
    mf.ModflowTdis(sim, time_units=unit, nper=len(periods), perioddata=periods)
    mf.ModflowIms(sim, outer_maximum=100, inner_maximum=300, outer_dvclose=1e-9, inner_dvclose=1e-10, rcloserecord='1e-8 strict')
    gwf = mf.ModflowGwf(sim, modelname=case, save_flows=True, list=f"{case}.lst")
    mf.ModflowGwfdis(gwf, length_units='METERS', nlay=shape[0], nrow=shape[1], ncol=shape[2], delr=spacing, delc=spacing, top=top, botm=bottom, idomain=domain)
    options = dict(perched=True, cvoptions='perched') if case == 'twri' else {}
    mf.ModflowGwfnpf(gwf, icelltype=icelltype, k=conductivity, k33=conductivity, save_specific_discharge=True, **options)
    mf.ModflowGwfic(gwf, strt=initial)
    mf.ModflowGwfchd(gwf, stress_period_data=chd)
    mf.ModflowGwfrcha(gwf, recharge=recharge)
    if case == 'twri':
        mf.ModflowGwfwel(gwf, stress_period_data=wells)
        mf.ModflowGwfdrn(gwf, stress_period_data=drains)
    else:
        mf.ModflowGwfwel(gwf, stress_period_data={1: wells})
        mf.ModflowGwfsto(gwf, iconvert=0, ss=1e-4, sy=0., steady_state={0:True}, transient={1:True})
    mf.ModflowGwfoc(gwf, head_filerecord=f'{case}.hds', budget_filerecord=f'{case}.cbc', saverecord=[('HEAD','ALL'),('BUDGET','ALL')], printrecord=[('BUDGET','ALL')])
    sim.write_simulation(silent=True)
    return sim


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--output', type=Path, required=True)
    p.add_argument('--mf6', default='mf6')
    p.add_argument('--write-only', action='store_true')
    args=p.parse_args()
    exe=shutil.which(args.mf6) if not args.write_only else args.mf6
    if not exe:
        p.error('mf6 executable not found')
    root=args.output.resolve()
    if any((root/c).exists() for c in ('twri','transient')):
        p.error('Demo case directory already exists; choose a fresh --output')
    for case in ('twri','transient'):
        folder=root/case
        sim=build_case(folder,case,exe)
        if not args.write_only:
            ok, lines=sim.run_simulation(silent=True,report=True)
            if not ok:
                raise RuntimeError('\n'.join(lines))
            h=flopy.utils.HeadFile(str(folder/f'{case}.hds'),precision='double')
            try:
                if case=='transient':
                    # First period is explicitly steady with no pumping.
                    np.savez(folder/'baseline.npz',natural_heads=h.get_data(kstpkper=(0,0)))
                print(f'{case}: {len(h.get_kstpkper())} saved states; {folder / "mfsim.nam"}')
            finally:
                h.close()


if __name__=='__main__':
    main()
