"""Fixed head ranges by layer across all saved time points (not across layers)."""
from __future__ import annotations
import numpy as np
from pump_viewer.analysis.work import checkpoint
from pump_viewer.analysis import HeadValidity


def scan_head_ranges(pump):
    g=pump.grid
    lows=np.full(g.nlay,np.inf,dtype=float)
    highs=np.full(g.nlay,-np.inf,dtype=float)
    for t in range(len(pump.heads.time_axis)):
        checkpoint()
        frame=np.asanyarray(pump.get_heads(t),dtype=np.float64)
        from pump_viewer.qc import field_validity
        valid=field_validity(pump,frame).valid   # scale from valid cells only (POR-01)
        for k in range(g.nlay):
            data=frame[k][valid[k]]
            if data.size:
                lows[k]=min(lows[k],float(np.min(data)))
                highs[k]=max(highs[k],float(np.max(data)))
    return tuple((float(lo),float(hi)) if np.isfinite(lo) else None
                 for lo,hi in zip(lows,highs))
