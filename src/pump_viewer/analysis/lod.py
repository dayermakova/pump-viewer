"""Display-only deterministic sample of original cells. Never use for statistics."""
import numpy as np


def sample_ids(valid, max_cells=None):
    ids=np.flatnonzero(np.asarray(valid,dtype=bool).ravel())
    if max_cells is None: return ids
    if type(max_cells) is not int or max_cells<1: raise ValueError('max_cells must be a positive integer')
    if len(ids)<=max_cells: return ids
    # Select evenly distributed source indices including first/last when possible.
    return ids[np.linspace(0,len(ids)-1,max_cells,dtype=np.int64)]
