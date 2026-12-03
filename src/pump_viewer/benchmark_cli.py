"""Reproducible, solver-free benchmarks for disk readers (not GUI/GPU timings)."""
from __future__ import annotations
import argparse
import json
import math
import os
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
from time import perf_counter
from contextlib import ExitStack
import numpy as np

HEAD = struct.Struct('<iidd16siii')
CBC = struct.Struct('<ii16siiiiddd')
SHAPES = {100_000:(10,100,100),1_000_000:(10,250,400)}
TARGETS = {
    100_000: dict(open_s=1.5,layer_p95_s=.05,frame_p95_s=.15,cbc_layer_p95_s=.05,peak_rss_mib=384.),
    1_000_000: dict(open_s=2.5,layer_p95_s=.10,frame_p95_s=.40,cbc_layer_p95_s=.10,peak_rss_mib=512.),
}


def write_fixture(root,shape,steps):
    """Standard little-endian double headers; analytical values in each cell.
    Generates HDS, MF6 UCN, and compact dense IMETH=1 CBC (STO-SS).
    """
    root=Path(root); root.mkdir(parents=True,exist_ok=True)
    nlay,nrow,ncol=shape; n=nrow*ncol
    plane=np.arange(n,dtype='<f8').reshape(nrow,ncol)/8
    with (root/'heads.hds').open('wb') as h,(root/'solute.ucn').open('wb') as u,(root/'budget.cbc').open('wb') as c:
        for step in range(1,steps+1):
            c.write(CBC.pack(step,1,b'STO-SS'.ljust(16),ncol,nrow,-nlay,1,1.,float(step),float(step)))
            for k in range(nlay):
                for file,text,offset in ((h,b'HEAD',100.),(u,b'CONCENTRATION',1.)):
                    file.write(HEAD.pack(step,1,float(step),float(step),text.ljust(16),ncol,nrow,k+1))
                    values=plane+offset+step+k
                    file.write(values.astype('<f8',copy=False).tobytes())
                rates=plane+step+k-n/16
                c.write(rates.astype('<f8',copy=False).tobytes())
    return root


def eager_head(path,shape,step):
    """Independent sequential payload read, no production reader/index/cache."""
    nlay,nrow,ncol=shape; n=nrow*ncol
    out=np.empty(shape,dtype=np.float64)
    with Path(path).open('rb') as f:
        f.seek(step*nlay*(HEAD.size+8*n))
        for k in range(nlay):
            raw=f.read(HEAD.size); assert len(raw)==HEAD.size
            out[k]=np.fromfile(f,dtype='<f8',count=n).reshape(nrow,ncol)
    return out


def eager_cbc(path,shape,step):
    n=math.prod(shape)
    with Path(path).open('rb') as f:
        f.seek(step*(CBC.size+8*n)+CBC.size)
        return np.fromfile(f,dtype='<f8',count=n).reshape(shape)


def rss_mib():
    import resource
    x=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return x/(2**20 if sys.platform=='darwin' else 1024)


def rss_snapshot(label):
    current=None
    try:
        if sys.platform.startswith('linux'):
            with open('/proc/self/status',encoding='utf-8') as f:
                current=next(float(line.split()[1])/1024 for line in f if line.startswith('VmRSS:'))
        else:
            current=float(subprocess.check_output(['ps','-o','rss=','-p',str(os.getpid())],text=True).strip())/1024
    except (OSError,ValueError,StopIteration,subprocess.SubprocessError): pass
    return dict(stage=label,current_rss_mib=current,peak_rss_mib=rss_mib())


def run_case(root,shape,steps,cache_mib=32,require_flopy=False,without_flopy=False):
    rss_stages=[rss_snapshot("before reader imports")]
    from pump_viewer.io.modflow.mf6_adapter import MF6HeadSource
    from pump_viewer.io.budget.reader import CellByCellBudgetSource
    from pump_viewer.io.budget.mf6 import MF6BudgetSource
    rss_stages.append(rss_snapshot("before FloPy import"))
    flopy=None
    if not without_flopy:
        try: import flopy  # load dependency before measured indexing
        except ImportError:
            if require_flopy: raise
    rss_stages.append(rss_snapshot("after FloPy import"))
    root=Path(root); count=math.prod(shape); layer=shape[0]//2; n=math.prod(shape[1:]); cap=int(cache_mib*2**20)
    write_fixture(root,shape,steps)
    rss_stages.append(rss_snapshot("after fixture generation"))
    paths=[root/'heads.hds',root/'solute.ucn',root/'budget.cbc']
    times={(i,0):float(i+1) for i in range(steps)}; deltas={key:1. for key in times}
    layer_times=[]; frame_times=[]; cbc_times=[]; mf6_times=[]; gross_times=[]
    with ExitStack() as stack:
        start=perf_counter()
        sources=[stack.enter_context(MF6HeadSource(path,nlay=shape[0],nrow=shape[1],ncol=shape[2],expected_text=text,cache_bytes=cap)) for path,text in zip(paths[:2],('HEAD','CONCENTRATION'))]
        classic=CellByCellBudgetSource(paths[2],shape,precision='double',endian='<'); stack.callback(classic.close)
        mf6=MF6BudgetSource(paths[2],shape,times,deltas) if flopy else None
        if mf6: stack.callback(mf6.close)
        open_s=perf_counter()-start
        rss_stages.append(rss_snapshot("after reader indexing"))
        assert all(s.disk_reads==0 and s.cache.bytes==0 for s in sources)
        # Measure a cold (at reader-cache level) plane, then verify every saved frame.
        for i in range(steps):
            for src,path in zip(sources,paths):
                before=src.disk_bytes; start=perf_counter(); plane=src.read_layer(i,layer); layer_times.append(perf_counter()-start)
                assert src.disk_bytes-before==n*8, 'Layer read touched more than one payload'
                start=perf_counter(); frame=src.read_frame(i); frame_times.append(perf_counter()-start)
                reference=eager_head(path,shape,i)
                np.testing.assert_array_equal(plane,reference[layer]); np.testing.assert_array_equal(frame,reference)
                del reference,frame,plane
            start=perf_counter(); plane=classic.read_layer(i,'STO-SS',layer); cbc_times.append(perf_counter()-start)
            reference=eager_cbc(paths[2],shape,i)
            np.testing.assert_array_equal(plane,reference[layer]); del plane
            if mf6 is not None:
                start=perf_counter(); plane=mf6.read_layer(i,'STO-SS',layer); mf6_times.append(perf_counter()-start)
                np.testing.assert_array_equal(plane,reference[layer]); del plane
                start=perf_counter(); term=mf6.gross_term(i,'STO-SS',np.ones(shape,dtype=bool)); gross_times.append(perf_counter()-start)
                np.testing.assert_allclose([term.inflow,term.outflow],[reference[reference>0].sum(),-reference[reference<0].sum()],rtol=1e-12,atol=1e-12)
                # Independent FloPy eager record validates offset interpretation too.
                np.testing.assert_array_equal(mf6._file.get_data(idx=i)[0],reference)
            del reference
        rss_stages.append(rss_snapshot("after paired data checks"))
        cache_peak=[src.cache.peak for src in sources]
        disk_bytes=[src.disk_bytes for src in sources]
        assert all(v<=cap for v in cache_peak)
    rss_stages.append(rss_snapshot("after closing binary sources"))
    # Separate 2D broad-phase index benchmark (number of polygons = cells per layer).
    from pump_viewer.io.modflow.spatial import PolygonIndex
    x,y=np.meshgrid(np.arange(shape[2],dtype=float),np.arange(shape[1],dtype=float))
    lower=np.column_stack((x.ravel(),y.ravel()))
    polygons=lower[:,None,:]+np.array([[0,0],[1,0],[1,1],[0,1]],dtype=float)[None,:,:]
    t=perf_counter(); index=PolygonIndex(polygons); spatial_build_s=perf_counter()-t
    q=np.array([shape[2]/2+.25,shape[1]/2+.25]); t=perf_counter(); candidates=index.point(q); spatial_point_s=perf_counter()-t
    assert candidates==[int(q[1])*shape[2]+int(q[0])]
    a=np.array([0.,.5]); b=np.array([float(shape[2]),.5]); t=perf_counter(); section=index.segment(a,b); spatial_section_s=perf_counter()-t
    assert section==list(range(shape[2]))
    rss_stages.append(rss_snapshot("after polygon index"))
    p95=lambda v: float(np.percentile(v,95)) if v else None
    metrics=dict(open_s=open_s,layer_p95_s=p95(layer_times),frame_p95_s=p95(frame_times),cbc_layer_p95_s=max(p95(cbc_times),p95(mf6_times) or 0.),peak_rss_mib=rss_mib())
    targets=TARGETS.get(count,{})
    return dict(cells=count,shape=list(shape),steps=steps,cache_limit_mib_per_source=cache_mib,
                cache_peak_bytes=cache_peak,disk_payload_bytes=disk_bytes,files_bytes=sum(p.stat().st_size for p in paths),
                numeric_exact=True,rss_stages=rss_stages,mf6_cbc_verified=mf6 is not None,classic_cbc_layer_p95_s=p95(cbc_times),mf6_cbc_layer_p95_s=p95(mf6_times),mf6_cbc_gross_p95_s=p95(gross_times),
                spatial=dict(polygons=n,build_s=spatial_build_s,point_s=spatial_point_s,section_s=spatial_section_s,point_candidates=len(candidates),section_candidates=len(section)),
                metrics=metrics,targets=targets,threshold_pass=all(metrics[k]<=v for k,v in targets.items()),
                scope='synthetic binary IO and AABB index, warm OS page cache; peak process RSS includes fixture generation, references and imports; excludes GUI/VTK and full FloPy simulation loading')


def main(argv=None):
    p=argparse.ArgumentParser(prog='pump-viewer benchmark')
    p.add_argument('--sizes',nargs='+',type=int,choices=list(SHAPES),default=list(SHAPES)); p.add_argument('--steps',type=int,default=8)
    p.add_argument('--cache-mib',type=float,default=32.); p.add_argument('--output',type=Path); p.add_argument('--strict',action='store_true'); p.add_argument('--require-flopy',action='store_true'); p.add_argument('--without-flopy',action='store_true',help='Omit FloPy CBC comparison for RSS isolation only')
    p.add_argument('--pmwin',type=Path,help='Real PMWIN directory (discret.dat, heads.dat, budget.dat)')
    p.add_argument('--heads',type=Path); p.add_argument('--budget',type=Path); p.add_argument('--shape',nargs=3,type=int,metavar=('NLAY','NROW','NCOL'))
    p.add_argument('--layer',type=int,help='1-based layer for real classic CBC/head layer checks'); p.add_argument('--max-states',type=int,help='Sample real states instead of checking all')
    p.add_argument('--cbc-layer-only',action='store_true',help='Verify only selected CBC layer (default: all layers)')
    p.add_argument('--worker',type=int,choices=list(SHAPES),help=argparse.SUPPRESS)
    a=p.parse_args(argv)
    if a.steps<2 or not math.isfinite(a.cache_mib) or a.cache_mib<0: p.error('steps >= 2 and finite nonnegative cache size required')
    if a.require_flopy and a.without_flopy: p.error('Choose --require-flopy or --without-flopy')
    if a.pmwin or a.heads or a.budget or a.shape:
        from .benchmark_pmwin import compare_readers
        try:
            data=compare_readers(project=a.pmwin,heads=a.heads,budget=a.budget,shape=a.shape,layer=a.layer,cache_mib=a.cache_mib,max_states=a.max_states,cbc_layer_only=a.cbc_layer_only)
            raw=json.dumps(data,indent=2,allow_nan=False)+'\n'
            if a.output: a.output.parent.mkdir(parents=True,exist_ok=True); a.output.write_text(raw,encoding='utf-8')
            print(raw,end=''); return 0
        except Exception as exc:
            print(f'Classic benchmark error: {exc}',file=sys.stderr); return 2
    if a.worker:
        with tempfile.TemporaryDirectory(prefix='pv-benchmark-') as tmp:
            result=run_case(tmp,SHAPES[a.worker],a.steps,a.cache_mib,a.require_flopy,a.without_flopy)
        print(json.dumps(result,allow_nan=False)); return 0
    reports=[]
    for size in a.sizes:
        # Fresh process per case: no contamination from previous ru_maxrss peaks.
        prefix=[sys.executable,'benchmark'] if getattr(sys,'frozen',False) else [sys.executable,'-m','pump_viewer.benchmark_cli']
        cmd=prefix+['--worker',str(size),'--steps',str(a.steps),'--cache-mib',str(a.cache_mib)]
        if a.require_flopy: cmd.append('--require-flopy')
        if a.without_flopy: cmd.append('--without-flopy')
        result=subprocess.run(cmd,capture_output=True,text=True)
        if result.returncode:
            print(result.stdout,file=sys.stderr); print(result.stderr,file=sys.stderr); return 2
        reports.append(json.loads(result.stdout))
    data=dict(benchmark='MVP-11',platform=sys.platform,python=sys.version.split()[0],numpy=np.__version__,results=reports)
    raw=json.dumps(data,indent=2,allow_nan=False)+'\n'
    if a.output: a.output.parent.mkdir(parents=True,exist_ok=True); a.output.write_text(raw,encoding='utf-8')
    print(raw,end='')
    return 2 if a.strict and not all(r['threshold_pass'] for r in reports) else 0


if __name__=='__main__': raise SystemExit(main())
