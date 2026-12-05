"""Strict MODPATH 7 ASCII readers. File identifiers are preserved (one-based).
No particle tracking is calculated here. Times are MODPATH tracking-clock values.
"""
from dataclasses import dataclass
from pathlib import Path
import math
import re

@dataclass(frozen=True)
class Point:
    group: int
    particle: int
    sequence: int
    node: int
    layer: int
    time: float
    x: float
    y: float
    z: float

@dataclass(frozen=True)
class Endpoint:
    start: Point
    end: Point
    status: int

    @property
    def duration(self):
        return abs(self.end.time-self.start.time)


def _int(v):
    return int(v)


def _float(v):
    n=float(v.replace('D','E').replace('d','e'))
    if not math.isfinite(n): raise ValueError('Non-finite MODPATH value')
    return n


def _point(group,particle,sequence,node,layer,time,x,y,z):
    ids=tuple(map(_int,(group,particle,sequence,node,layer)))
    if min(ids)<=0: raise ValueError('Expected positive MODPATH file identifiers')
    return Point(*ids,*map(_float,(time,x,y,z)))


def _header(f,kind):
    if not re.match(r'^\s*MODPATH_'+kind.upper()+r'_FILE\s+7(?:\s|$)',f.readline(),re.I):
        raise ValueError(f'Expected MODPATH 7 {kind} file')
    first=None
    for line in f:
        if line.strip().upper()=='END HEADER': return first
        if first is None and line.strip(): first=line.split()
    raise ValueError('Missing END HEADER')


def _rows(f):
    for line in f:
        if line.strip(): yield line.split()


def pathlines(path):
    tracks={}; sequences=set()
    with Path(path).open(encoding='ascii') as f:
        _header(f,'pathline'); rows=iter(_rows(f))
        for h in rows:
            if len(h)!=4: raise ValueError('Invalid pathline block header')
            seq,g,p,n=map(int,h); key=(g,p)
            if min(seq,g,p,n)<=0 or key in tracks or seq in sequences: raise ValueError('Invalid or duplicate pathline block')
            sequences.add(seq); points=[]
            for _ in range(n):
                r=next(rows,None)
                if r is None or len(r)!=11: raise ValueError('Truncated or invalid pathline record')
                points.append(_point(g,p,seq,r[0],r[8],r[4],r[1],r[2],r[3]))
            tracks[key]=tuple(points)
    if not tracks: raise ValueError('Empty pathline file')
    return tracks


def timeseries(path):
    tracks={}
    with Path(path).open(encoding='ascii') as f:
        _header(f,'timeseries')
        for r in _rows(f):
            # MP7 layout: timepoint, timestep, time, sequence, group, local ID,
            # node, local XYZ, global/model XYZ, layer (14 fields).
            if len(r)!=14: raise ValueError('Expected 14 fields in MP7 timeseries record')
            pt=_point(r[4],r[5],r[3],r[6],r[13],r[2],r[10],r[11],r[12])
            tracks.setdefault((pt.group,pt.particle),[]).append(pt)
    if not tracks: raise ValueError('Empty timeseries file')
    return {k:tuple(v) for k,v in tracks.items()}


def endpoints(path):
    result={}
    with Path(path).open(encoding='ascii') as f:
        h=_header(f,'endpoint')
        if not h or h[0] not in ('1','2'): raise ValueError('Missing endpoint tracking direction')
        direction='forward' if h[0]=='1' else 'backward'
        for r in _rows(f):
            if len(r)!=26: raise ValueError('Expected 26 fields in MP7 endpoint record')
            seq,g,p=map(int,r[:3]); key=(g,p)
            if key in result: raise ValueError('Duplicate endpoint particle')
            start=_point(g,p,seq,r[6],r[7],r[4],r[11],r[12],r[13])
            end=_point(g,p,seq,r[16],r[17],r[5],r[21],r[22],r[23])
            result[key]=Endpoint(start,end,int(r[3]))
    if not result: raise ValueError('Empty endpoint file')
    return direction,result


def ordered(points,endpoint=None):
    """Sort by elapsed clock from release, retaining ties and file order."""
    t0=endpoint.start.time if endpoint else points[0].time
    if endpoint is None:
        # Pathline order gives release; timeseries without endpoint has no guaranteed release sample.
        t0=points[0].time
    return tuple(sorted(points,key=lambda p:abs(p.time-t0))),t0
