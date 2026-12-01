"""Read-only optional DRN/HFB overlays for a cell-exact section.

Classic DRN1 and HFB1 formats: Processing Modflow 4.1 appendix A-18/A-28.
Non-parameterized MODFLOW-2005 DRN and HFB6 also supported. Unsupported
records produce warnings; they never manufacture features or block head data.
"""
from __future__ import annotations
from dataclasses import dataclass
from pathlib import Path
import math
import shlex


@dataclass(frozen=True)
class Drain:
    k: int
    i: int
    j: int
    elevation: float


@dataclass(frozen=True)
class Barrier:
    k: int
    first: tuple[int,int]
    second: tuple[int,int]
    hydraulic_characteristic: float | None = None


@dataclass(frozen=True)
class SectionFeatures:
    drains: tuple[tuple[Drain,...],...] = ()  # indexed by stress period
    barriers: tuple[Barrier,...] = ()
    sources: tuple[str,...] = ()
    warnings: tuple[str,...] = ()

    def markers(self, geometry, kper):
        g = geometry
        cells = {(int(i),int(j)): n for n,(i,j) in enumerate(zip(g.rows,g.columns))}
        result = []
        if 0 <= kper < len(self.drains):
            for d in self.drains[kper]:
                n = cells.get((d.i,d.j))
                if n is None: continue
                low, high = float(g.bottom[d.k,n]),float(g.top[d.k,n])
                inside = low <= d.elevation <= high
                result.append(dict(kind='DRN',layer=d.k+1,row=d.i+1,column=d.j+1,
                                   distance=float(g.distance[n]), elevation=d.elevation,
                                   display_elevation=d.elevation if inside else (low+high)/2,
                                   elevation_in_cell=inside))
        # A barrier is crossed only when the ordered path actually passes from
        # one of its adjacent cells into the other (not a corner/tangent touch).
        ordered = [(int(i),int(j)) for i,j in zip(g.rows,g.columns)]
        faces = {frozenset((a,b)): n for n,(a,b) in enumerate(zip(ordered,ordered[1:]))}
        for b in self.barriers:
            n = faces.get(frozenset((b.first,b.second)))
            if n is None: continue
            low = float(max(g.bottom[b.k,n],g.bottom[b.k,n+1]))
            high = float(min(g.top[b.k,n],g.top[b.k,n+1]))
            if high <= low: continue
            result.append(dict(kind='HFB',layer=b.k+1,distance=float(g.edges[n+1]),
                               bottom=low,top=high,cells=[[i+1,j+1] for i,j in (b.first,b.second)]))
        return tuple(result)


def _lines(path):
    raw = path.read_bytes()
    try: text = raw.decode('utf-8-sig')
    except UnicodeDecodeError: text = raw.decode('cp1252')
    return [line for raw in text.splitlines() if (line:=raw.split('#',1)[0].split('!',1)[0].rstrip()).strip()]


def _tokens(line,n):
    tokens = line.split()
    if len(tokens) < n and len(line)>=10*n:
        tokens = [line[i*10:(i+1)*10].strip() for i in range(n)] + line[n*10:].split()
    if len(tokens)<n: raise ValueError('incomplete record')
    return tokens


def _number(text):
    val = float(text.replace('D','E').replace('d','e'))
    if not math.isfinite(val): raise ValueError('non-numeric value')
    return val


def _cell(shape,k,i,j):
    if not all(0 <= v < limit for v,limit in zip((k,i,j),shape)):
        raise ValueError('indices outside grid')


def read_drains(path,shape,nper,modern=False):
    lines=iter(_lines(path)); header=next(lines).split()
    if header[0].upper()=='PARAMETER':
        if not modern or int(header[1]) != 0:
            raise ValueError('parameterized DRN unsupported')
        header=next(lines).split()
    maximum=int(header[0]); int(header[1])
    if maximum<0: raise ValueError('negative MXDRN')
    periods=[]
    for period in range(nper):
        tokens=_tokens(next(lines),2 if modern else 1)
        count=int(tokens[0])
        if modern and int(tokens[1]) != 0: raise ValueError('parameterized DRN unsupported')
        if count<0:
            if not periods: raise ValueError('ITMP<0 in first period')
            periods.append(periods[-1]); continue
        if count>maximum: raise ValueError('ITMP exceeds MXDRN')
        drains=[]
        for _ in range(count):
            t=_tokens(next(lines),5)
            k,i,j=(int(v)-1 for v in t[:3]); _cell(shape,k,i,j)
            elevation=_number(t[3]); conductance=_number(t[4])
            if conductance<0: raise ValueError('negative DRN conductance')
            if conductance>0: drains.append(Drain(k,i,j,elevation))
        periods.append(tuple(drains))
    return tuple(periods)


def read_barriers(path,shape,modern=False):
    lines=iter(_lines(path)); header=next(lines).split(); result=[]
    def record(k,t):
        i,j,i2,j2=(int(v)-1 for v in t[:4]); _cell(shape,k,i,j); _cell(shape,k,i2,j2)
        if abs(i-i2)+abs(j-j2)!=1: raise ValueError('HFB is not between adjacent cells')
        result.append(Barrier(k,(i,j),(i2,j2),_number(t[4])))
    # PMWIN fixed-width I10 headers may carry a descriptive suffix.
    # Some exports retain the HFB NAM label for a nonparameterized HFB6 list.
    if not modern and len(header)>=3:
        try: modern = int(header[0]) == 0 and int(header[1]) >= 0 and int(header[2]) >= 0
        except ValueError: pass
    if modern:
        if len(header)<3 or int(header[0]) != 0: raise ValueError('parameterized HFB6 unsupported')
        count=int(header[2]);
        if count<0: raise ValueError('negative NHFBNP')
        for _ in range(count):
            t=_tokens(next(lines),6); record(int(t[0])-1,t[1:])
        # HFB6 NACTHFB (zero for non-parameterized input).
        remaining=list(lines)
        if remaining and (len(remaining)!=1 or int(remaining[0].split()[0])!=0):
            raise ValueError('unsupported records after HFB6')
    else:
        total=int(header[0]);
        if total<0: raise ValueError('unsupported header HFB1')
        for k in range(shape[0]):
            count=int(next(lines).split()[0])
            if count<0: raise ValueError('negative NBRLAY')
            for _ in range(count): record(k,_tokens(next(lines),5))
        if len(result)!=total or list(lines): raise ValueError('HFB1 record count differs from NHFB')
    return tuple(result)


def load_features(dataset):
    """Load optional DRN/HFB data once for both section and particle views.

    For PMWIN projects, the conventional ``drn.dat``/``hfb1.dat`` names are
    used only when no corresponding package is declared in the unique NAM.
    This is the same fallback used by the particle tracer; no unrelated files
    are searched outside the model directory.
    """
    if dataset.metadata.source_format == "mf6":
        return SectionFeatures(warnings=("MF6 DRN/HFB overlays not supported in MVP",))
    paths = [Path(p) for p in dataset.metadata.source_files]
    pmwin = dataset.metadata.source_format.startswith('pmwin')
    names = [p for p in paths if p.suffix.lower()=='.nam']
    root = paths[0].parent if paths else None
    if pmwin and not names and root is not None:
        names = sorted(root.glob('*.nam'))
    if len(names)>1:
        return SectionFeatures(warnings=('DRN/HFB: multiple NAM files; overlay ambiguous',))

    entries={}; warnings=[]; sources=[]
    if names:
        name=names[0]
        try:
            for line in _lines(name):
                t=shlex.split(line, posix=True)
                if len(t)>=3 and t[0].upper() in ('DRN','HFB','HFB1','HFB6'):
                    kind=t[0].upper()
                    kind='HFB' if kind in ('HFB','HFB1') else kind
                    if kind in entries: raise ValueError(f'duplicate {kind}')
                    entries[kind]=name.parent/t[2]
        except (OSError,ValueError,UnicodeError) as exc:
            return SectionFeatures(warnings=(f'DRN/HFB: {name.name}: {exc}',))

    # Some PMWIN exports omit a NAM, or use an unrecognised package label.
    # Only conventional names in the same model directory are eligible.
    if pmwin and root is not None:
        if 'DRN' not in entries and (root/'drn.dat').is_file():
            entries['DRN']=root/'drn.dat'
        if 'HFB' not in entries and (root/'hfb1.dat').is_file():
            entries['HFB']=root/'hfb1.dat'

    if not entries:
        return SectionFeatures()
    drains=(); barriers=()
    nper=max(p.kper for p in dataset.heads.time_axis.points)+1
    if 'DRN' in entries:
        path=entries['DRN']
        try:
            drains=read_drains(path,dataset.grid.shape,nper,modern=not pmwin); sources.append(str(path))
        except (OSError,ValueError,IndexError,StopIteration,UnicodeError) as exc:
            warnings.append(f'DRN not shown: {path.name}: {type(exc).__name__} {exc}')
    for kind in ('HFB','HFB6'):
        if kind not in entries: continue
        path=entries[kind]
        try:
            barriers += read_barriers(path,dataset.grid.shape,modern=kind=='HFB6'); sources.append(str(path))
        except (OSError,ValueError,IndexError,StopIteration,UnicodeError) as exc:
            warnings.append(f'HFB not shown: {path.name}: {type(exc).__name__} {exc}')
    return SectionFeatures(drains,barriers,tuple(sources),tuple(warnings))
