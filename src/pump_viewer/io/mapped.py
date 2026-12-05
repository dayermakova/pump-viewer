"""Bounded, offset-based reads of immutable simulation output files.

Return owned arrays; no memmap view or file handle escapes the call.
Do not run a solver which writes to a file currently open in the viewer.
"""
from collections import OrderedDict
import mmap
import math
import os
import numpy as np


def cache_limit(default=32 * 2**20,env="PV_RESULT_CACHE_MIB"):
    value=os.environ.get(env)
    if value is None: return default
    n=float(value)
    if not np.isfinite(n) or n<0: raise ValueError(f'{env} must be finite and nonnegative')
    return int(n*2**20)


class ArrayCache:
    """Byte-bounded LRU, not a bound on total process RSS. Caller owns locking."""
    def __init__(self, limit):
        if limit<0: raise ValueError('Negative cache limit')
        self.limit=int(limit); self.bytes=0; self.peak=0; self.items=OrderedDict()
    def get(self,key):
        if key not in self.items: return None
        self.items.move_to_end(key); return self.items[key].copy()
    def put(self,key,value):
        if key in self.items: self.bytes-=self.items.pop(key).nbytes
        if value.nbytes>self.limit or self.limit==0: return
        while self.bytes+value.nbytes>self.limit:
            self.bytes-=self.items.popitem(last=False)[1].nbytes
        a=value.copy(); a.flags.writeable=False; self.items[key]=a; self.bytes+=a.nbytes
        self.peak=max(self.peak,self.bytes)
    def clear(self):
        self.items.clear(); self.bytes=0


def mapped_array(handle,offset,dtype,shape):
    """Map precisely one contiguous payload, then copy before closing mapping."""
    dtype=np.dtype(dtype); size=math.prod(shape)*dtype.itemsize
    if offset<0 or size<0 or offset+size>os.fstat(handle.fileno()).st_size:
        raise ValueError(f'Binary record truncated at offset {offset}')
    if size==0: return np.empty(shape,dtype=dtype)
    start=offset-offset%mmap.ALLOCATIONGRANULARITY
    with mmap.mmap(handle.fileno(),offset-start+size,access=mmap.ACCESS_READ,offset=start) as m:
        return np.ndarray(shape,dtype=dtype,buffer=m,offset=offset-start).copy()
