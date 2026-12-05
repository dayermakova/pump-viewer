"""Compare MVP-11 layer mmap against the pre-MVP-11 seek/read implementation.

Both head readers share the existing validated header index; the old reader's
payload implementation is reproduced, not a fully eager all-times loader.
Classic CBC previously decoded a full term before selecting its layer.
"""
from contextlib import ExitStack
from pathlib import Path
from time import perf_counter
import numpy as np
from .io.modflow.head_reader import ModflowBinaryHeadSource
from .io.modflow.head_index import IncompleteFrameError
from .io.modflow.binary_probe import BinaryHeadError
from .io.budget.reader import CellByCellBudgetSource
from .benchmark_cli import rss_snapshot


class PreviousHeadSource(ModflowBinaryHeadSource):
    def _read_record(self, record):
        if self._file.closed: raise ValueError('binary-head source is closed')
        self._file.seek(record.data_offset)
        data=self._file.read(record.data_nbytes)
        if len(data)!=record.data_nbytes: raise BinaryHeadError('Truncated previous-reader payload')
        return np.frombuffer(data,dtype=np.dtype(self.index.format.float_dtype)).reshape(self.index.nrow,self.index.ncol).astype(np.float32 if self.index.format.precision=='single' else np.float64,copy=True)

    def read_frame(self,time_index):
        f=self.index.frame(time_index)
        if not f.complete: raise IncompleteFrameError('Incomplete frame')
        return np.stack([self._read_record(f.layer(k)) for k in range(self.index.nlay)],axis=0)


def timed(fn):
    t=perf_counter(); out=fn(); return out,perf_counter()-t


def selected(n,max_states):
    if n<=0: raise ValueError('No saved states')
    if max_states is None or max_states>=n: return range(n)
    if max_states<1: raise ValueError('--max-states must be positive')
    return np.linspace(0,n-1,max_states,dtype=int).tolist()


def summary(samples):
    if not samples: return None
    a=np.asarray(samples,dtype=float)
    return dict(samples=len(a),p50_s=float(np.percentile(a,50)),p95_s=float(np.percentile(a,95)),total_s=float(a.sum()))


def compare_readers(*,project=None,heads=None,budget=None,shape=None,layer=None,cache_mib=0,max_states=None,cbc_layer_only=False):
    stages=[rss_snapshot('start')]
    times={}
    if project:
        from .io.pmwin.discret_reader import PmwinDiscretReader
        from .io.budget.service import period_times
        p=Path(project); d=PmwinDiscretReader().read(p/'discret.dat')
        real_shape=(d.nlay,d.nrow,d.ncol)
        if shape and tuple(shape)!=real_shape: raise ValueError('--shape conflicts with discret.dat')
        shape=real_shape; heads=Path(heads) if heads else (p/'heads.dat' if (p/'heads.dat').is_file() else p/'last_heads.bin'); budget=Path(budget) if budget else p/'budget.dat'
        times,_=period_times([(x.perlen,x.nstp,x.tsmult) for x in d.stress_periods])
    if not heads or not shape: raise ValueError('Provide --pmwin or --heads with --shape NLAY NROW NCOL')
    shape=tuple(shape); k=shape[0]//2 if layer is None else layer-1
    if not 0<=k<shape[0]: raise ValueError('Layer outside grid')
    kw=dict(nlay=shape[0],nrow=shape[1],ncol=shape[2],strict=True)
    cap=int(cache_mib*2**20)
    samples={name:[] for name in ('head_old_layer','head_new_layer','head_old_frame','head_new_frame','cbc_old_layer','cbc_new_layer')}
    n_head=n_budget=n_terms=0
    with ExitStack() as stack:
        old,old_open=timed(lambda:PreviousHeadSource(heads,cache_bytes=0,**kw)); stack.enter_context(old)
        new,new_open=timed(lambda:ModflowBinaryHeadSource(heads,cache_bytes=cap,**kw)); stack.enter_context(new)
        stages.append(rss_snapshot('after head indexing'))
        if old.index.frames!=new.index.frames or old.index.incomplete_frames: raise ValueError('Head index mismatch or incomplete frame')
        # Alternate order to avoid always giving one implementation a warmer OS cache.
        for i in selected(len(new.time_axis),max_states):
            i=int(i)
            for name,of,nf in [('layer',lambda:old.read_layer(i,k),lambda:new.read_layer(i,k)),('frame',lambda:old.read_frame(i),lambda:new.read_frame(i))]:
                if i%2: b,tn=timed(nf); a,to=timed(of)
                else: a,to=timed(of); b,tn=timed(nf)
                np.testing.assert_array_equal(a,b); del a,b
                samples['head_old_'+name].append(to); samples['head_new_'+name].append(tn)
            n_head+=1
        stages.append(rss_snapshot('after paired heads'))
        cbc_open=None
        if budget:
            cbc,cbc_open=timed(lambda:CellByCellBudgetSource(budget,shape,times=times)); stack.callback(cbc.close)
            stages.append(rss_snapshot('after CBC indexing'))
            for i in selected(len(cbc),max_states):
                i=int(i)
                for name in cbc.get_terms(i):
                    # Pre-MVP-11 full-array decoder unchanged; compare net values.
                    of=lambda:cbc.read_term(i,name); nf=lambda:cbc.read_layer(i,name,k)
                    if n_terms%2: b,tn=timed(nf); a,to=timed(of)
                    else: a,to=timed(of); b,tn=timed(nf)
                    np.testing.assert_array_equal(a[k],b)
                    if not cbc_layer_only:
                        for other in range(shape[0]):
                            if other!=k: np.testing.assert_array_equal(a[other],cbc.read_layer(i,name,other))
                    del a,b
                    samples['cbc_old_layer'].append(to); samples['cbc_new_layer'].append(tn); n_terms+=1
                n_budget+=1
            stages.append(rss_snapshot('after paired CBC'))
        result=dict(benchmark='MVP-12 real classic binary comparison',shape=list(shape),layer=k+1,head_saved_states=len(new.time_axis),head_checked_states=n_head,cbc_saved_states=len(cbc) if budget else None,cbc_checked_states=n_budget,cbc_terms_checked=n_terms,cbc_layers_checked_per_term=(1 if cbc_layer_only else shape[0]) if budget else None,numeric_exact=True,all_saved_states_checked=(n_head==len(new.time_axis) and (not budget or n_budget==len(cbc))),cache_limit_mib=cache_mib,cache_peak_bytes=new.cache.peak,head_old_open_s=old_open,head_new_open_s=new_open,cbc_open_s=cbc_open,metrics={n:summary(v) for n,v in samples.items()},head_file_bytes=Path(heads).stat().st_size,cbc_file_bytes=Path(budget).stat().st_size if budget else None,notes='Both HEAD readers already indexed before MVP-11; old uses seek/read + stack, new mmap + bounded LRU. Classic CBC old full-term decode/slice vs new layer read, sparse cases still decode. Timings paired in one process, alternating order, OS cache not flushed. RSS is combined process, not per-reader peak. HEAD full frames and CBC net terms checked (all layers by default, timed selected-layer access only); no gross-flow comparison.')
    stages.append(rss_snapshot('after close')); result['rss_stages']=stages
    return result
