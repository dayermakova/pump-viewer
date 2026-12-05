#!/usr/bin/env python3
"""Generate accepted TWRI/transient calibration fixtures plus explicit zone maps."""
import argparse
from pathlib import Path
import shutil
import numpy as np
import flopy
from generate_mf6_calibration_demos import generate


def main():
    p=argparse.ArgumentParser(description=__doc__); p.add_argument('--output',required=True,type=Path); p.add_argument('--mf6',default='mf6'); a=p.parse_args(); exe=shutil.which(a.mf6)
    if not exe: p.error('mf6 executable not found')
    root=a.output.resolve(); root.mkdir(parents=True,exist_ok=False)
    generate(root,exe)
    for case in ('twri','transient'):
        folder=root/case
        sim=flopy.mf6.MFSimulation.load(sim_ws=str(folder),verbosity_level=0,strict=True,lazy_io=True)
        dis=sim.get_model(case).get_package('DIS'); domain=dis.idomain.array; shape=(int(dis.nlay.get_data()),int(dis.nrow.get_data()),int(dis.ncol.get_data()))
        zones=np.ones(shape,dtype=np.int32); zones[:,:,shape[2]//2:]=2
        if domain is not None: zones[np.asarray(domain).reshape(shape)<=0]=0
        np.save(folder/'zones.npy',zones)
        if case=='transient':
            h=flopy.utils.HeadFile(str(folder/'transient.hds'),precision='double')
            try: np.savez(folder/'baseline.npz',natural_heads=h.get_data(kstpkper=(0,0)))
            finally: h.close()
    print(root)


if __name__=='__main__': main()
