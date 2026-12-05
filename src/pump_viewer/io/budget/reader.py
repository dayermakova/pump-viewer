"""Read classic MODFLOW budgets without retaining cell arrays in the index."""
from __future__ import annotations
from dataclasses import dataclass
from pathlib import Path
import math
import re
import struct
import numpy as np
from pump_viewer.io.mapped import mapped_array
from pump_viewer.analysis.work import checkpoint


class BudgetFormatError(ValueError):
    pass


FACE_TERMS = ('FLOW RIGHT FACE', 'FLOW FRONT FACE', 'FLOW LOWER FACE')


@dataclass(frozen=True)
class BudgetTerm:
    name: str
    inflow: float
    outflow: float


@dataclass(frozen=True)
class BudgetRecord:
    kstp: int
    kper: int
    totim: float | None
    rates: tuple[BudgetTerm, ...]
    volumes: tuple[BudgetTerm, ...] | None
    rate_totals: tuple[float, float, float, float | None]
    volume_totals: tuple[float, float, float, float | None] | None
    source: str

    @property
    def key(self):
        return self.kstp, self.kper


_NUMBER = r'[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[EDed][+-]?\d+)?'
# MODFLOW uses fixed-width integer fields: STEP 99, STEP100, PERIOD100.
_HEADER = re.compile(r'VOLUMETRIC\s+BUDGET\s+FOR\s+ENTIRE\s+MODEL\s+AT\s+END\s+OF\s+TIME\s+STEP\s*(\d+)(?:\s*,?\s+IN)?\s*,?\s+STRESS\s+PERIOD\s*(\d+)', re.I)
_HEADER_START = re.compile(r'VOLUMETRIC\s+BUDGET\s+FOR\s+ENTIRE\s+MODEL\s+AT\s+END\s+OF', re.I)
_PAIR = re.compile(r'([A-Z][A-Z0-9 _/().%-]*?)\s*=\s*('+_NUMBER+r')\s+([A-Z][A-Z0-9 _/().%-]*?)\s*=\s*('+_NUMBER+r')\s*$', re.I)


def _float(value):
    result = float(value.upper().replace('D', 'E'))
    if not math.isfinite(result):
        raise BudgetFormatError('Non-finite budget value')
    return result


def _name(s):
    return ' '.join(s.strip().upper().replace('_', ' ').split()).replace('IN - OUT','IN-OUT')


class ListingBudgetReader:
    def __init__(self, path, *, times=None, time_unit=None):
        self.path = Path(path)
        self.records = self._read(times or {}, time_unit)

    def _read(self, times, time_unit):
        records = []
        key = None
        sides = None
        side = None
        summary = None
        seen = set()
        unit_cols = {'seconds': 0, 'minutes': 1, 'hours': 2, 'days': 3, 'years': 4}
        def finish():
            if key is None:
                return
            if key in seen:
                raise BudgetFormatError(f'{self.path}: duplicate budget {key}')
            seen.add(key)
            incoming, outgoing = sides
            if 'TOTAL IN' not in incoming or 'TOTAL OUT' not in outgoing or not all(x in summary for x in ('IN-OUT', 'PERCENT DISCREPANCY')):
                raise BudgetFormatError(f'{self.path}: incomplete budget block {key}')
            names = tuple(dict.fromkeys([n for n in incoming if n != 'TOTAL IN'] + [n for n in outgoing if n != 'TOTAL OUT']))
            if any(n not in incoming or n not in outgoing for n in names):
                raise BudgetFormatError(f'{self.path}: term without inflow/outflow pair {key}')
            def terms(i):
                return tuple(BudgetTerm(n, incoming[n][i], outgoing[n][i]) for n in names)
            def totals(i):
                return incoming['TOTAL IN'][i], outgoing['TOTAL OUT'][i], summary['IN-OUT'][i], summary['PERCENT DISCREPANCY'][i]
            if listed_time is not None and key in times and not math.isclose(listed_time,times[key],rel_tol=1e-4,abs_tol=1e-6):
                raise BudgetFormatError(f'{self.path}: listing time differs from schedule {key}')
            records.append(BudgetRecord(*key, times.get(key, listed_time), terms(1), terms(0), totals(1), totals(0), str(self.path)))
        with self.path.open(encoding='ascii', errors='replace') as f:
            for lineno, line in enumerate(f):
                if lineno % 4096 == 0: checkpoint()
                h = _HEADER.search(line)
                if h:
                    finish()
                    key = (int(h[1])-1, int(h[2])-1)
                    sides, side, summary, listed_time = ({}, {}), None, {}, None
                    continue
                if _HEADER_START.search(line):
                    raise BudgetFormatError(f'{self.path}: invalid budget block header: {line.strip()}')
                if key is None:
                    continue
                # MODFLOW prints TIME SUMMARY after the two budget columns.
                if re.match(r'^\s*TOTAL TIME\s+', line, re.I):
                    values = re.findall(_NUMBER, line.upper().split('TOTAL TIME',1)[1])
                    col = unit_cols.get(getattr(time_unit, 'value', time_unit))
                    if col is not None and len(values) == 5:
                        listed_time = _float(values[col])
                    elif len(values) == 1:
                        listed_time = _float(values[0])
                if 'PERCENT DISCREPANCY' in summary:
                    continue
                stripped = line.strip().upper()
                if re.fullmatch(r'IN:\s+IN:', stripped):
                    side = 0
                elif re.fullmatch(r'OUT:\s+OUT:', stripped):
                    side = 1
                m = _PAIR.search(line.strip())
                if m:
                    a,b = _name(m[1]), _name(m[3])
                    if a != b:
                        raise BudgetFormatError(f'{self.path}: different terms in two columns: {a}, {b}')
                    pair = _float(m[2]), _float(m[4])
                    if a in ('IN-OUT', 'PERCENT DISCREPANCY'):
                        summary[a] = pair
                    elif side is not None:
                        if a in sides[side] or min(pair)<0:
                            raise BudgetFormatError(f'{self.path}: invalid term {a}')
                        sides[side][a] = pair
        finish()
        if not records:
            raise BudgetFormatError(f'{self.path}: volumetric budget blocks not found')
        return tuple(records)


@dataclass(frozen=True)
class CellRecord:
    kstp: int
    kper: int
    name: str
    offset: int
    end: int
    imeth: int
    totim: float | None
    delt: float | None
    naux: int = 0
    count: int = 0

    @property
    def key(self):
        return self.kstp, self.kper


class CellByCellBudgetSource:
    """Structured classic MODFLOW CBC, full or compact (IMETH 0–5).

    Zero-based time index in file order; get_terms/read_term/face_flows.
    Full arrays are created only on explicit reads, never during indexing.
    A repeated package name is summed by read_term; raw records remain accessible.
    """
    def __init__(self, path, shape, *, times=None, precision='auto', endian='auto'):
        self.path = Path(path)
        self.shape = tuple(shape)
        if len(self.shape)!=3 or any(x<=0 for x in self.shape):
            raise ValueError('Invalid CBC grid shape')
        self.size = math.prod(self.shape)
        self.times = dict(times or {})
        self.arrays_read = 0
        errors = []
        matches = []
        for e in ('<','>') if endian=='auto' else (endian,):
            for p in ('single','double') if precision=='auto' else (precision,):
                if e not in ('<','>') or p not in ('single','double'):
                    raise ValueError('Invalid CBC precision or byte order')
                dtype = np.dtype(e+('f4' if p=='single' else 'f8'))
                try:
                    matches.append((e,dtype,self._scan(e,dtype)))
                except (BudgetFormatError, struct.error, OverflowError) as exc:
                    errors.append(str(exc))
        if len(matches)!=1:
            raise BudgetFormatError(f'{self.path}: CBC corrupt or ambiguous format: '+ '; '.join(errors[:4]))
        self.endian, self.dtype, self.records = matches[0]
        self._by_key = {}
        for r in self.records:
            self._by_key.setdefault(r.key, []).append(r)
        self.keys = tuple(self._by_key)
        self.compact = any(r.totim is not None for r in self.records)
        self._totims = {}
        self._deltas = {}
        for key, rs in self._by_key.items():
            ts = {r.totim for r in rs if r.totim is not None}
            ds = {r.delt for r in rs if r.delt is not None}
            if len(ts)>1 or len(ds)>1:
                raise BudgetFormatError(f'{self.path}: inconsistent CBC time {key}')
            t = next(iter(ts), self.times.get(key))
            if t is not None and key in self.times and not math.isclose(t,self.times[key],rel_tol=1e-6,abs_tol=1e-7):
                raise BudgetFormatError(f'{self.path}: CBC TOTIM differs from schedule {key}')
            self._totims[key] = t
            self._deltas[key] = next(iter(ds), None)

    def _scan(self, e, dtype):
        end = self.path.stat().st_size
        records = []
        real = dtype.itemsize
        nlay,nrow,ncol = self.shape
        def read(f,n):
            data=f.read(n)
            if len(data)!=n:
                raise BudgetFormatError('truncated header')
            return data
        def integer(f):
            return struct.unpack(e+'i',read(f,4))[0]
        with self.path.open('rb') as f:
            while f.tell()<end:
                if len(records) % 128 == 0: checkpoint()
                s,p,text,c,r,l = struct.unpack(e+'ii16siii',read(f,36))
                if (abs(l),r,c)!=self.shape or s<=0 or p<=0 or any(x<32 or x>126 for x in text):
                    raise BudgetFormatError(f'invalid header at offset {f.tell()-36}')
                name=_name(text.decode('ascii'))
                if not name:
                    raise BudgetFormatError('empty TEXT')
                imeth=0; totim=delt=None; naux=count=0
                if l<0:
                    imeth=integer(f)
                    delt,pertim,totim=struct.unpack(e+('fff' if real==4 else 'ddd'),read(f,3*real))
                    if not all(math.isfinite(v) and v>=0 for v in (delt,pertim,totim)):
                        raise BudgetFormatError('invalid compact CBC time')
                if imeth in (0,1):
                    offset=f.tell(); length=self.size*real
                elif imeth in (2,5):
                    if imeth==5:
                        naux=integer(f)-1
                        if not 0<=naux<=1000:
                            raise BudgetFormatError('invalid NAUX')
                        read(f,naux*16)
                    count=integer(f)
                    if count<0:
                        raise BudgetFormatError('negative NLIST')
                    offset=f.tell(); length=count*(4+(1+naux)*real)
                elif imeth==3:
                    offset=f.tell(); length=nrow*ncol*(4+real)
                elif imeth==4:
                    offset=f.tell(); length=nrow*ncol*real
                else:
                    raise BudgetFormatError(f'IMETH={imeth} unsupported (classic MODFLOW 0–5 only)')
                stop=offset+length
                if stop>end:
                    raise BudgetFormatError(f'truncated data {name}')
                records.append(CellRecord(s-1,p-1,name,offset,stop,imeth,totim,delt,naux,count))
                f.seek(stop)
        if not records:
            raise BudgetFormatError('empty CBC')
        return tuple(records)

    def __len__(self):
        return len(self.keys)

    def _key(self,index):
        if not isinstance(index,int) or not 0<=index<len(self):
            raise IndexError(index)
        return self.keys[index]

    def totim(self,index):
        return self._totims[self._key(index)]

    def delt(self,index):
        return self._deltas[self._key(index)]

    def get_terms(self,index):
        return tuple(dict.fromkeys(r.name for r in self._by_key[self._key(index)]))

    def read_record(self,record):
        r=record
        with self.path.open('rb') as f:
            f.seek(r.offset)
            data=f.read(r.end-r.offset)
        if len(data)!=r.end-r.offset:
            raise BudgetFormatError(f'{self.path}: CBC changed or truncated')
        self.arrays_read+=1
        if r.imeth in (0,1):
            a=np.frombuffer(data,self.dtype).reshape(self.shape).copy()
        elif r.imeth in (2,5):
            d=np.dtype([('node',self.endian+'i4'),('q',self.dtype),('aux',self.dtype,(r.naux,))])
            entries=np.frombuffer(data,dtype=d,count=r.count)
            nodes=entries['node'].astype(np.int64)-1
            if np.any((nodes<0)|(nodes>=self.size)):
                raise BudgetFormatError('CBC: node outside grid')
            a=np.zeros(self.size,dtype=np.float64)
            np.add.at(a,nodes,entries['q']); a=a.reshape(self.shape)
        elif r.imeth==3:
            n=self.shape[1]*self.shape[2]
            layers=np.frombuffer(data,self.endian+'i4',count=n).astype(np.int64)
            q=np.frombuffer(data,self.dtype,count=n,offset=4*n)
            if np.any((layers<0)|(layers>self.shape[0])) or np.any((layers==0)&(q!=0)):
                raise BudgetFormatError('CBC: invalid IMETH=3 layer')
            a=np.zeros(self.shape,dtype=self.dtype); valid=layers>0
            a.reshape(self.shape[0],-1)[layers[valid]-1,np.flatnonzero(valid)]=q[valid]
        else:
            a=np.zeros(self.shape,dtype=self.dtype); a[0]=np.frombuffer(data,self.dtype).reshape(self.shape[1:])
        if not np.isfinite(a).all():
            raise BudgetFormatError(f'CBC: non-finite flow {r.name}')
        return a

    def read_layer(self,index,name,layer):
        """Net flow for one classic CBC layer. Dense records are mapped directly.
        List/layer-selector formats retain the existing decoder and validation.
        """
        if type(layer) is not int or not 0<=layer<self.shape[0]: raise IndexError(layer)
        records=[r for r in self._by_key[self._key(index)] if r.name==_name(name)]
        if not records: raise KeyError(name)
        out=None; n=math.prod(self.shape[1:]); dtype=self.dtype
        for r in records:
            if r.imeth in (0,1):
                with self.path.open('rb') as f:
                    a=mapped_array(f,r.offset+layer*n*dtype.itemsize,dtype,self.shape[1:])
                self.arrays_read+=1
            else:
                a=self.read_record(r)[layer].copy()
            if not np.isfinite(a).all(): raise BudgetFormatError('CBC: non-finite flow')
            if out is None: out=a.astype(np.float64) if len(records)>1 else a
            else: out+=a
        return out

    def read_term(self,index,name):
        matches=[r for r in self._by_key[self._key(index)] if r.name==_name(name)]
        if not matches:
            raise KeyError(name)
        a=self.read_record(matches[0])
        if len(matches)>1:
            a=a.astype(np.float64)
            for r in matches[1:]:
                a+=self.read_record(r)
        return a

    def gross_term(self,index,name,mask):
        incoming=outgoing=0.
        for r in self._by_key[self._key(index)]:
            if r.name!=_name(name): continue
            if r.imeth in (2,5):
                with self.path.open('rb') as f:
                    f.seek(r.offset); data=f.read(r.end-r.offset)
                if len(data)!=r.end-r.offset: raise BudgetFormatError('CBC truncated')
                self.arrays_read+=1
                d=np.dtype([('node',self.endian+'i4'),('q',self.dtype),('aux',self.dtype,(r.naux,))])
                entries=np.frombuffer(data,dtype=d,count=r.count)
                nodes=entries['node'].astype(np.int64)-1
                if np.any((nodes<0)|(nodes>=self.size)): raise BudgetFormatError('CBC: node outside grid')
                q=entries['q'][mask.ravel()[nodes]]
            else: q=self.read_record(r)[mask]
            if not np.isfinite(q).all(): raise BudgetFormatError('CBC: non-finite flow')
            incoming+=float(np.sum(q,where=q>0,dtype=np.float64))
            outgoing-=float(np.sum(q,where=q<0,dtype=np.float64))
        return BudgetTerm(_name(name),incoming,outgoing)

    def face_flows(self,index):
        """Right (+column), front (+row), lower (+layer); positive outward."""
        return tuple(self.read_term(index,n) for n in FACE_TERMS)

    def close(self):
        """No persistent file handles; safe to call repeatedly."""
