#!/usr/bin/env python3
"""Generate and run two fresh matched MF6 pairs; no existing case is modified."""
import argparse
from pathlib import Path
import shutil
import numpy as np
from generate_mf6_demos import build_case as flow_case
from generate_mf6_gwt_demo import build_case as plume_case


def generate(root, exe):
    import flopy
    root=Path(root); root.mkdir(parents=True,exist_ok=False)
    for suffix,pumping,injection in [('a',-300.,100.),('b',-600.,200.)]:
        for kind in ('transient','plume'):
            folder=root/f'{kind}-{suffix}'
            sim=flow_case(folder,'transient',exe,pumping=pumping) if kind=='transient' else plume_case(folder,exe,injection_concentration=injection)
            ok, log=sim.run_simulation(silent=True,report=True)
            if not ok: raise RuntimeError('\n'.join(log))
            if kind=='transient':
                h=flopy.utils.HeadFile(str(folder/'transient.hds'),precision='double')
                try:
                    np.savez(folder/'baseline.npz',natural_heads=h.get_data(kstpkper=(0,0)))
                finally: h.close()
            print(folder/'mfsim.nam')


def main():
    p=argparse.ArgumentParser(description=__doc__); p.add_argument('--output',type=Path,required=True); p.add_argument('--mf6',default='mf6'); args=p.parse_args()
    exe=shutil.which(args.mf6)
    if not exe: p.error('mf6 executable not found')
    generate(args.output.resolve(),exe)


if __name__=='__main__': main()
