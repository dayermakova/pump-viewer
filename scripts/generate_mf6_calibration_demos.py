#!/usr/bin/env python3
"""Generate synthetic measurements with deterministic additive errors, not field data."""
import argparse
import csv
from pathlib import Path
import shutil
import flopy
from generate_mf6_demos import build_case


def generate(root, exe):
    root=Path(root).resolve()
    for case in ('twri','transient'):
        folder=root/case
        sim=build_case(folder,case,exe)
        sites=[('well_a',(0,3,3),-0.1),('well_b',(0,5,6),0.1),('well_c',(0,6,8),-0.3),('well_d',(0,8,9),0.3)]
        gwf=sim.get_model(case)
        flopy.mf6.ModflowUtlobs(gwf,filename=f'{case}.obs',digits=15,continuous={f'{case}.obs.csv':[(name,'HEAD',cell) for name,cell,_ in sites]})
        sim.write_simulation(silent=True)
        ok,lines=sim.run_simulation(silent=True,report=True)
        if not ok: raise RuntimeError('\n'.join(lines))
        heads=flopy.utils.HeadFile(str(folder/f'{case}.hds'),precision='double')
        try:
            with (folder/'measurements.csv').open('w',newline='',encoding='utf-8') as f:
                w=csv.writer(f); w.writerow(['id','layer','row','column','totim','observed'])
                for t in heads.get_times():
                    frame=heads.get_data(totim=t)
                    for name,cell,noise in sites:
                        h=float(frame[cell])
                        if abs(h)>=1e29: raise ValueError(f'Demo observation dry: {case} {name}')
                        w.writerow([name,*(v+1 for v in cell),t,h+noise])
        finally: heads.close()
        print(case,folder/'measurements.csv')


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__); p.add_argument('--output',required=True); p.add_argument('--mf6',default='mf6'); a=p.parse_args()
    exe=shutil.which(a.mf6)
    if not exe: p.error('mf6 executable not found')
    generate(a.output,exe)
