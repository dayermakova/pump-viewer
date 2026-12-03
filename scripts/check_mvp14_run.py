#!/usr/bin/env python3
"""Run an already solved transient demo in a copy and verify all saved heads."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import numpy as np


def snapshot(folder):
    result={}
    for p in folder.rglob('*'):
        if p.is_file():
            h=hashlib.sha256()
            with p.open('rb') as f:
                for block in iter(lambda:f.read(1024*1024),b''): h.update(block)
            result[str(p.relative_to(folder))]=(h.hexdigest(),p.stat().st_mtime_ns)
    return result


def compare_saved_heads(ds, h, expected=11):
    times = list(h.get_times())
    assert len(ds.heads.time_axis) == len(times) == expected
    for i, point in enumerate(ds.heads.time_axis.points):
        assert point.totim == times[i]
        np.testing.assert_array_equal(ds.get_heads(i), h.get_data(totim=point.totim))


def main():
    p=argparse.ArgumentParser(description=__doc__); p.add_argument('--source',required=True,type=Path); p.add_argument('--work-root',required=True,type=Path); p.add_argument('--mf6',required=True); a=p.parse_args()
    before=snapshot(a.source)
    subprocess.run([sys.executable,'-m','pump_viewer','run','--modflow',str(a.source/'mfsim.nam'),'--exe',a.mf6,'--work-root',str(a.work_root)],check=True)
    assert before==snapshot(a.source),'Source files changed'
    manifests=list(a.work_root.glob('pv-run-*/run.json')); assert len(manifests)==1
    r=json.loads(manifests[0].read_text()); assert r['status']=='success' and r['normal_termination'] and r['returncode']==0 and r['viewer_args']
    work=manifests[0].parent
    assert (work/'convergence.png').read_bytes().startswith(b'\x89PNG') and (work/'solver.log').is_file()
    assert len({(x['kper'],x['kstp']) for s in r['diagnostics'] if s['metric']=='outer_dvmax' for x in s['points']})==11
    from flopy.utils import HeadFile
    from pump_viewer.io.modflow import load_modflow_project
    ds=load_modflow_project(r['model'])
    try:
        with HeadFile(str(a.source/'transient.hds'),precision='double') as h:
            compare_saved_heads(ds,h)
    finally: ds.close()
    print('PASS: real MF6 rerun; 11 saved states identical; original hashes/mtimes unchanged; solver log and convergence PNG')


if __name__=='__main__': main()
