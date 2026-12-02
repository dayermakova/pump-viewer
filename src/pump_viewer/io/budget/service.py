"""Budget discovery, exact time matching and conservative control volumes."""
from __future__ import annotations
from dataclasses import replace
from pathlib import Path
import math
import shlex
import re
import numpy as np
from .reader import BudgetFormatError, BudgetRecord, BudgetTerm, CellByCellBudgetSource, ListingBudgetReader, FACE_TERMS


def period_times(periods):
    times, deltas = {}, {}
    t=0.
    for kper,(length,n,mult) in enumerate(periods):
        length,n,mult=float(length),int(n),float(mult)
        if not math.isfinite(length) or not math.isfinite(mult) or length<=0 or n<=0 or mult<=0:
            raise BudgetFormatError('Invalid stress-period schedule')
        # Normalised geometric weights avoid overflow for long periods.
        weights=np.exp((np.arange(n)- (n-1 if mult>=1 else 0))*math.log(mult))
        steps=length*weights/weights.sum()
        start=t
        for kstp,dt in enumerate(steps):
            t+=float(dt)
            if kstp==n-1: t=start+length
            times[kstp,kper]=t
            deltas[kstp,kper]=float(dt)
    return times,deltas


def model_budget_units(model):
    """Package IPAKCB values, not an assumed head or budget unit."""
    units=set()
    for package in model.packagelist:
        value=getattr(package,'ipakcb',None)
        if value is not None:
            try: unit=int(value)
            except (ValueError,TypeError): continue
            if unit>0: units.add(unit)
    return tuple(sorted(units))


def read_zones(path, shape):
    """Plain PMWIN integer grids, PMWIN array controls, or USGS zone files.

    USGS INTERNAL (nIw)/(FREE), CONSTANT, optional header. The original
    fixed-width alignment is preserved. External files are not followed.
    """
    path=Path(path)
    lines=[s.split('#',1)[0].rstrip() for s in path.read_text(encoding='utf-8-sig').splitlines()]
    lines=[s for s in lines if s.strip() and not s.lstrip().startswith('!')]
    nlay,nrow,ncol=shape
    if not lines: raise BudgetFormatError(f'{path}: empty zone map')
    if lines[0].split() in (list(map(str,shape)),list(map(str,shape[::-1]))) and (sum(len(s.split()) for s in lines)>math.prod(shape) or any(re.search(r'INTERNAL|CONSTANT|\(\d+I',s,re.I) for s in lines[1:])):
        lines.pop(0)
    def ints(line,width=None):
        if width:
            return [int(line[i:i+width]) for i in range(0,len(line),width) if line[i:i+width].strip()]
        return [int(s) for s in line.split()]
    try:
        pmwin_control=any(re.match(r'^\s*\d+\s+[-+]?\d+(?:\.\d+)?\s*\(\s*\d+I',s,re.I) for s in lines)
        if pmwin_control:
            # Reuse the already accepted PMWIN LOCAT/CNSTNT/FMTIN parser.
            from pump_viewer.io.pmwin._text_arrays import array
            class ZoneCursor:
                def __init__(self): self.path=path; self.pos=0
                def take(self,label):
                    if self.pos>=len(lines): raise ValueError(f'EOF {label}')
                    line=lines[self.pos]; self.pos+=1; return line
            c=ZoneCursor(); values=[]
            for k in range(nlay):
                values.extend(array(c,nrow*ncol,f'ZONE L{k+1}',integer=True,row_width=ncol)[0].tolist())
            if c.pos!=len(lines): raise ValueError('extra zone rows')
        elif any(re.match(r'^\s*(INTERNAL|CONSTANT)\b',s,re.I) for s in lines):
            values=[]; pos=0
            for _ in range(nlay):
                control=lines[pos].strip().upper(); pos+=1
                if control.startswith('CONSTANT '):
                    values.extend([int(control.split()[1])]*(nrow*ncol)); continue
                if not control.startswith('INTERNAL'):
                    raise ValueError('expected INTERNAL/CONSTANT')
                fmt=re.search(r'\(\s*\d*I(\d+)\s*\)',control)
                width=int(fmt[1]) if fmt else None
                layer=[]
                while len(layer)<nrow*ncol:
                    line=lines[pos]; pos+=1
                    if width:
                        try: row=ints(line,width)
                        except ValueError: row=ints(line)
                    else: row=ints(line)
                    layer.extend(row)
                if len(layer)!=nrow*ncol: raise ValueError('extra layer zone values')
                values.extend(layer)
            if pos!=len(lines): raise ValueError('extra zone rows')
        else:
            values=[v for s in lines for v in ints(s)]
        if len(values)!=math.prod(shape) or any(v<0 or v>2**31-1 for v in values):
            raise ValueError('zone size or IDs do not match grid')
        return np.asarray(values,dtype=np.int32).reshape(shape)
    except (ValueError,IndexError) as exc:
        raise BudgetFormatError(f'{path}: zone format error: {exc}') from exc


def _totals(terms):
    incoming=math.fsum(t.inflow for t in terms); outgoing=math.fsum(t.outflow for t in terms)
    delta=incoming-outgoing
    return incoming,outgoing,delta,200*delta/(incoming+outgoing) if incoming+outgoing else None


def _split(name,a):
    return BudgetTerm(name,float(np.sum(a,where=a>0,dtype=np.float64)),float(-np.sum(a,where=a<0,dtype=np.float64)))


class ZoneBudgetService:
    def __init__(self, source, zones=None, *, deltas=None):
        self.source=source
        self.zones=zones
        self.deltas=dict(deltas or {})
        self._cache={}
        if zones is not None and zones.shape!=source.shape:
            raise BudgetFormatError('Zone shape differs from CBC')

    def rates(self,index,scope='domain',number=None):
        if getattr(self.source, 'domain_only', False) and scope != 'domain':
            raise BudgetFormatError('MF6 MVP supports whole-model budgets only')
        cache_key=index,scope,number
        if cache_key in self._cache: return self._cache[cache_key]
        src=self.source
        if scope=='layer':
            if number is None or not 0<=number<src.shape[0]: raise ValueError('Invalid layer')
            mask=np.zeros(src.shape,bool); mask[number]=True
        elif scope=='zone':
            if self.zones is None or number is None or number<=0: raise ValueError('No zone map')
            mask=self.zones==number
            if not mask.any(): raise ValueError('Zone absent')
        elif scope=='domain': mask=np.ones(src.shape,bool)
        else: raise ValueError('Unknown budget mode')
        names=src.get_terms(index)
        if scope!='domain':
            required=[]
            for name,axis in zip(FACE_TERMS,(2,1,0)):
                # Only directions intersecting the control-volume boundary
                # are required; an entire layer has no horizontal interfaces.
                if name not in names and np.any(np.diff(mask,axis=axis)):
                    required.append(name)
            if required: raise BudgetFormatError('No face flows: '+', '.join(required))
        terms=[]
        for name in names:
            if name in FACE_TERMS:
                if scope=='domain': continue
                axis=(2,1,0)[FACE_TERMS.index(name)]
                a=src.read_term(index,name)
                left=[slice(None)]*3; right=left.copy(); left[axis]=slice(None,-1); right[axis]=slice(1,None)
                l,r=mask[tuple(left)],mask[tuple(right)]
                q=a[tuple(left)]
                # Positive q flows from low index cell to its high-index neighbour.
                # Same control volume cancels; zone 0 is outside, not a sink by fiat.
                crossing=np.concatenate((-q[l & ~r],q[~l & r]))
                terms.append(_split(name,crossing))
            else:
                # List entries can contain opposite flows at one cell: preserve
                # gross IN/OUT rather than netting them before summation.
                terms.append(src.gross_term(index,name,mask))
        result=tuple(terms)
        self._cache[cache_key]=result
        return result

    def record(self,index,scope='domain',number=None,*,cumulative=False,period=False):
        src=self.source; key=src._key(index); rates=self.rates(index,scope,number)
        volumes=None
        if cumulative or period:
            keys=src.keys[:index+1]
            if period: keys=tuple(k for k in keys if k[1]==key[1])
            expected=(0,key[1] if period else 0)
            acc={}; valid=True
            for k in keys:
                if k!=expected:
                    valid=False; break
                i=src.keys.index(k)
                dt=src.delt(i)
                if dt is None: dt=self.deltas.get(k)
                if dt is None or dt<=0:
                    valid=False; break
                for term in self.rates(i,scope,number):
                    v=acc.setdefault(term.name,[0.,0.]); v[0]+=term.inflow*dt; v[1]+=term.outflow*dt
                if i+1<=index and src.keys[i+1][1]!=k[1]:
                    # Schedule is required to establish the previous period's end.
                    if self.deltas and (k[0]+1,k[1]) in self.deltas: valid=False; break
                    if not self.deltas: valid=False; break
                    expected=(0,k[1]+1)
                else: expected=(k[0]+1,k[1])
            if valid: volumes=tuple(BudgetTerm(n,*v) for n,v in acc.items())
        return BudgetRecord(*key,src.totim(index),rates,volumes,_totals(rates),_totals(volumes) if volumes is not None else None,str(src.path))


class BudgetProject:
    """Independent budget timeline; optional input errors do not break heads UI."""
    def __init__(self, directory, *, shape=None, times=None, deltas=None, time_unit=None, length_unit=None, mm4=False, nam=None, zones_path=None, budget_units=None):
        self.directory=Path(directory); self.shape=shape; self.time_unit=time_unit; self.length_unit=length_unit
        self.errors=[]; self.listing=None; self.cbc=None; self.service=None; self.zone_source=None; self.zones=None
        self.times=dict(times or {}); self.deltas=dict(deltas or {})
        root=self.directory
        paths={p.name.lower():p for p in root.iterdir() if p.is_file() and not p.name.startswith('._')} if root.is_dir() else {}
        namfiles=[p for p in paths.values() if p.suffix.lower()=='.nam']
        nam=Path(nam) if nam else (namfiles[0] if len(namfiles)==1 else None)
        list_path=None; cbc_paths=[]
        if nam:
            try:
                for line in nam.read_text(errors='replace').splitlines():
                    parts=shlex.split(line,comments=True,posix=False)
                    if len(parts)<3: continue
                    kind=parts[0].upper(); raw=parts[2].strip('\"\''); p=root/raw
                    if kind in ('LIST','LISTING'): list_path=p
                    if kind=='DATA(BINARY)' and ((int(parts[1]) in budget_units if budget_units is not None else parts[1]=='50') or p.suffix.lower() in ('.cbc','.bud','.cbb') or p.name.lower()=='budget.dat'):
                        cbc_paths.append(p)
            except (OSError,ValueError) as exc: self.errors.append(f'NAM: {exc}')
        if list_path is None or not list_path.is_file():
            list_path=paths.get('output.dat') or next((p for p in paths.values() if p.suffix.lower() in ('.lst','.list')),None)
        self.listing_path=list_path
        if list_path is not None and list_path.is_file():
            try:
                self.listing=ListingBudgetReader(list_path,times=self.times,time_unit=time_unit)
                self.times.update({r.key:r.totim for r in self.listing.records if r.totim is not None})
            except (BudgetFormatError,OSError,ValueError) as exc: self.errors.append(f'Listing: {exc}')
        cbc_paths.extend(p for p in paths.values() if p.name.lower()=='budget.dat' or p.suffix.lower() in ('.cbc','.bud','.cbb'))
        candidates=list({p.absolute():p for p in cbc_paths if p.is_file()}.values())
        self.cbc_path=candidates[0] if len(candidates)==1 else None
        if len(candidates)>1: self.errors.append('Multiple CBC files found: merging unsupported: '+', '.join(map(str,candidates)))
        if self.cbc_path and shape:
            try: self.cbc=CellByCellBudgetSource(self.cbc_path,shape,times=self.times)
            except (OSError,BudgetFormatError) as exc: self.errors.append(f'CBC: {exc}')
        elif self.cbc_path: self.errors.append('CBC found but grid geometry unknown')
        zone_path=Path(zones_path) if zones_path else paths.get('wblzone.dat')
        if zone_path is not None:
            try:
                if shape is None: raise BudgetFormatError('Unknown grid shape')
                self.zones=read_zones(zone_path,shape); self.zone_source=str(zone_path)
            except (OSError,BudgetFormatError,ValueError) as exc: self.errors.append(f'Zones: {exc}')
        elif (mm4 or ('mm4.nam' in paths and shape==(5,208,209))) and shape and shape[0]==5:
            self.zones=np.zeros(shape,np.int32); self.zones[0]=1; self.zones[2]=2
            self.zone_source='mm4: zone 1 = L1; zone 2 = L3 (brief rule)'
        if self.cbc: self.service=ZoneBudgetService(self.cbc,self.zones,deltas=self.deltas)
        self._listing={r.key:r for r in self.listing.records} if self.listing else {}
        self.keys=tuple(sorted(set(self._listing)|set(self.cbc.keys if self.cbc else ()),key=lambda k:(k[1],k[0])))

    def totim(self,key):
        if key in self._listing and self._listing[key].totim is not None: return self._listing[key].totim
        if self.cbc and key in self.cbc.keys: return self.cbc.totim(self.cbc.keys.index(key))
        return self.times.get(key)

    def record(self,key,scope='domain',number=None,*,cumulative=False,period=False):
        if scope=='domain' and key in self._listing:
            r=self._listing[key]
            if period and key[1]>0:
                previous=[x for x in self._listing if x[1]==key[1]-1]
                end=max(previous,default=None)
                if end is None or not self.deltas or (end[0]+1,end[1]) in self.deltas:
                    return replace(r,volumes=None,volume_totals=None)
                before=self._listing[end]
                b={t.name:t for t in before.volumes}
                if not set(b).issubset(t.name for t in r.volumes): return replace(r,volumes=None,volume_totals=None)
                terms=tuple(BudgetTerm(t.name,t.inflow-b.get(t.name,BudgetTerm(t.name,0,0)).inflow,t.outflow-b.get(t.name,BudgetTerm(t.name,0,0)).outflow) for t in r.volumes)
                return replace(r,volumes=terms,volume_totals=_totals(terms))
            return r
        if self.service and key in self.cbc.keys:
            return self.service.record(self.cbc.keys.index(key),scope,number,cumulative=cumulative,period=period)
        raise ValueError('No budget data for selected step/mode')

    @classmethod
    def from_dataset(cls,dataset,*,zones_path=None):
        md=dataset.metadata
        if md.source_format == 'mf6':
            from .mf6 import MF6BudgetSource
            times, deltas = period_times(md.budget_periods)
            # Bypass classic NAM/listing/CBC discovery completely; OC is authoritative.
            obj = cls.__new__(cls)
            obj.directory = Path(md.source_files[0]).parent
            obj.shape, obj.time_unit, obj.length_unit = dataset.grid.shape, md.time_unit, md.length_unit
            obj.times, obj.deltas = times, deltas
            obj.errors = ['MF6 MVP: saved CBC terms only; completeness not verified against listing. Original budget panel is domain-only; use Zone Budget for saved zonal rates. Particle tracking unavailable.']
            obj.listing = obj.listing_path = obj.cbc = obj.service = obj.zones = obj.zone_source = None
            obj._listing = {}; obj.keys = ()
            raw = md.geometry_provenance.get('mf6_cbc')
            obj.cbc_path = Path(raw) if raw else None
            if zones_path:
                obj.errors.append('MF6 zone map ignored in original budget panel; use zonebudget subcommand or Zone Budget dialog')
            if obj.cbc_path and obj.cbc_path.is_file():
                try:
                    obj.cbc = MF6BudgetSource(obj.cbc_path, obj.shape, times, deltas)
                    obj.keys = obj.cbc.keys
                    obj.service = ZoneBudgetService(obj.cbc, deltas=deltas)
                except (ValueError, OSError) as exc:
                    obj.errors.append(f'MF6 CBC: {exc}')
            else:
                obj.errors.append('No saved MF6 OC budget file')
            return obj
        paths=[Path(p) for p in md.source_files]
        nam=next((p for p in paths if p.suffix.lower()=='.nam'),None)
        dis=next((p for p in paths if p.name.lower()=='discret.dat'),None)
        root=(nam or dis or (paths[0] if paths else Path('.')/'dummy')).parent
        times,deltas={},{}
        if dis:
            from pump_viewer.io.pmwin.discret_reader import PmwinDiscretReader
            d=PmwinDiscretReader().read(dis)
            times,deltas=period_times([(p.perlen,p.nstp,p.tsmult) for p in d.stress_periods])
        elif getattr(md,'budget_periods',None): times,deltas=period_times(md.budget_periods)
        times.update({(p.kstp,p.kper):p.totim for p in dataset.heads.time_axis.points})
        return cls(root,shape=dataset.grid.shape,times=times,deltas=deltas,time_unit=md.time_unit,length_unit=md.length_unit,mm4=md.source_format=='pmwin-mm4',nam=nam,zones_path=zones_path,budget_units=getattr(md,'budget_units',None))
