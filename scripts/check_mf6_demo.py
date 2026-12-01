#!/usr/bin/env python3
"""Read-only smoke/benchmark for a solved MF6 case, no Qt required."""
import argparse
import json
from time import perf_counter
from pump_viewer.io.modflow import load_modflow_project
from pump_viewer.io.budget import BudgetProject
from pump_viewer.analysis import HeadValidity


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('nam')
    args=parser.parse_args()
    start=perf_counter(); ds=load_modflow_project(args.nam); opened=perf_counter()
    project=None
    try:
        project=BudgetProject.from_dataset(ds); indexed=perf_counter()
        rows=[]
        for i in sorted({0,len(ds.heads.time_axis)//2,len(ds.heads.time_axis)-1}):
            t=perf_counter(); h=ds.get_heads(i); elapsed=perf_counter()-t
            point=ds.heads.time_axis.by_index(i)
            valid=HeadValidity.classify(h,ds.boundaries.ibound,hdry=ds.metadata.hdry,hnoflo=ds.metadata.hnoflo).valid
            key=point.kstp,point.kper
            row=dict(index=i,totim=point.totim,read_ms=elapsed*1000,valid=int(valid.sum()),frame_bytes=h.nbytes,
                     minimum=float(h[valid].min()) if valid.any() else None,maximum=float(h[valid].max()) if valid.any() else None)
            if key in project.keys:
                t=perf_counter(); r=project.record(key); row['budget_ms']=(perf_counter()-t)*1000
                row['budget_totals']=r.rate_totals
            rows.append(row)
        print(json.dumps(dict(model=ds.metadata.name,shape=ds.grid.shape,frames=len(ds.heads.time_axis),
            open_seconds=opened-start,budget_index_seconds=indexed-opened,budget_frames=len(project.keys),warnings=project.errors,samples=rows),indent=2,allow_nan=False))
        return 0 if project.keys else 2
    finally:
        if project and project.cbc: project.cbc.close()
        ds.close()


if __name__=='__main__':
    raise SystemExit(main())
