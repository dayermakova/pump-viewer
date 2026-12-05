"""Instantaneous saved-CBC zonal control volumes, with directed transfers."""
import csv
import json
import math
from pathlib import Path
from collections import defaultdict
import numpy as np
from .reader import BudgetFormatError, FACE_TERMS
from .service import BudgetProject, read_zones
from .mf6 import TERMS, DIAGNOSTICS

CLASSIC_TERMS = frozenset({'STORAGE', 'CONSTANT HEAD', 'WELLS', 'DRAINS', 'RECHARGE',
                           'RIVER LEAKAGE', 'HEAD DEP BOUNDS', 'ET', 'EVAPOTRANSPIRATION',
                           'SPECIFIED FLOWS'})


def zones_array(values, shape):
    a = np.asarray(values)
    if a.shape != tuple(shape) or a.dtype.kind not in 'iu' or np.any(a < 0) or np.any(a > 2147483647):
        raise BudgetFormatError('Zones must be a nonnegative integer array matching (layer,row,column)')
    return a.astype(np.int32, copy=True)


def load_zones(path, shape):
    p = Path(path)
    if p.suffix.lower() == '.npy':
        return zones_array(np.load(p, allow_pickle=False), shape)
    if p.suffix.lower() == '.csv':
        a = np.full(shape, -1, dtype=np.int64)
        with p.open(encoding='utf-8-sig', newline='') as f:
            reader = csv.DictReader(f)
            if set(reader.fieldnames or ()) != {'layer','row','column','zone'}:
                raise BudgetFormatError('CSV requires layer,row,column,zone')
            for row in reader:
                cell = tuple(int(row[k])-1 for k in ('layer','row','column'))
                if any(i < 0 or i >= n for i,n in zip(cell,shape)) or a[cell] != -1:
                    raise BudgetFormatError('Duplicate or out-of-range zone cell')
                zone = int(row['zone'])
                if not 0 <= zone <= 2147483647: raise BudgetFormatError('Invalid zone ID')
                a[cell] = zone
        return zones_array(a, shape)
    return zones_array(read_zones(p, shape), shape)


def mf6_edges(ia, ja, flow, size):
    """FLOW-JA-FACE positive into row node; diagonal is residual, not flow."""
    ia, ja = np.asarray(ia), np.asarray(ja)
    q = np.asarray(flow, dtype=float).ravel()
    if (ia.shape != (size+1,) or ja.ndim != 1 or ia.dtype.kind not in 'iu' or ja.dtype.kind not in 'iu'
        or ia[0] != 0 or ia[-1] != len(ja) or len(q) != len(ja) or np.any(np.diff(ia) < 0)
        or np.any(ja < 0) or np.any(ja >= size) or not np.isfinite(q).all()):
        raise BudgetFormatError('Invalid GRB connectivity or FLOW-JA-FACE')
    # Empty rows are permitted for inactive cells. Every nonempty row starts with its diagonal.
    nonempty = np.flatnonzero(np.diff(ia))
    if not np.array_equal(ja[ia[nonempty]], nonempty):
        raise BudgetFormatError('GRB missing row diagonal')
    src = np.repeat(np.arange(size), np.diff(ia))
    mask = src != ja
    a, b, v = src[mask], ja[mask], q[mask]
    # Check each directed connection has exactly one reciprocal entry and opposite flow.
    key = a.astype(np.int64)*size+b
    order = np.argsort(key)
    keys = key[order]
    reverse = b.astype(np.int64)*size+a
    pos = np.searchsorted(keys, reverse)
    if np.any(np.diff(keys)==0) or np.any(pos>=len(keys)) or not np.array_equal(keys[pos], reverse):
        raise BudgetFormatError('GRB missing or duplicate reciprocal connection')
    if not np.allclose(v, -v[order[pos]], rtol=1e-8, atol=1e-9):
        raise BudgetFormatError('FLOW-JA-FACE reciprocal rates disagree')
    keep = a < b
    return a[keep], b[keep], -v[keep]  # positive from a to b


def external_entries(data, shape):
    a = np.asarray(data)
    size = math.prod(shape)
    if a.dtype.names is not None:
        if not {'node','q'} <= set(a.dtype.names):
            raise BudgetFormatError('CBC list missing node or q')
        nodes = np.asarray(a['node'], dtype=np.int64).ravel()-1
        q = np.asarray(a['q'], dtype=float).ravel()
    else:
        if a.shape != tuple(shape):
            raise BudgetFormatError(f'Unsupported CBC array shape {a.shape}')
        nodes = np.arange(size); q = a.astype(float).ravel()
    if np.any(nodes<0) or np.any(nodes>=size) or not np.isfinite(q).all():
        raise BudgetFormatError('Invalid CBC node or rate')
    return nodes,q


def aggregate(zones, active, edges, external):
    """external yields (name, zero-based nodes, signed rate into model)."""
    z = np.asarray(zones).ravel(); active = np.asarray(active,bool).ravel()
    if len(z)!=len(active) or np.any(z[~active]!=0):
        raise BudgetFormatError('Inactive cells must have zone 0')
    ids = sorted(set(map(int,z[active]))-{0})
    if not ids: raise BudgetFormatError('No positive active zones')
    totals=defaultdict(lambda:[0.,0.]); transfers=defaultdict(float)
    def add(zone, name, rates):
        q=np.asarray(rates,float)
        if not np.isfinite(q).all(): raise BudgetFormatError('Nonfinite rate')
        t=totals[int(zone),name]; t[0]+=float(q[q>0].sum()); t[1]-=float(q[q<0].sum())
    for name,nodes,q in external:
        if np.any(~active[nodes] & (np.abs(q)>1e-9)):
            raise BudgetFormatError(f'{name}: nonzero flow in inactive cell')
        for zone in ids: add(zone,name,q[z[nodes]==zone])
    for a,b,q in edges:
        a,b,q=np.asarray(a),np.asarray(b),np.asarray(q,float)
        if not np.isfinite(q).all(): raise BudgetFormatError('Nonfinite face flow')
        if np.any((~active[a]|~active[b]) & (np.abs(q)>1e-9)):
            raise BudgetFormatError('Nonzero flow connected to inactive cell')
        mask=active[a]&active[b]&(z[a]!=z[b])&(q!=0)
        za,zb,v=z[a[mask]],z[b[mask]],q[mask]
        f=np.where(v>0,za,zb); t=np.where(v>0,zb,za)
        if len(v):
            pairs, inv=np.unique(np.column_stack((f,t)),axis=0,return_inverse=True)
            for (i,j),rate in zip(pairs,np.bincount(inv.ravel(),weights=np.abs(v))):
                transfers[int(i),int(j)]+=float(rate)
    for (a,b),q in sorted(transfers.items()):
        if a: add(a,f'ZONE {b}',[-q])
        if b: add(b,f'ZONE {a}',[q])
    rows=[dict(zone=z,component=n,inflow=v[0],outflow=v[1],net=v[0]-v[1]) for (z,n),v in sorted(totals.items())]
    summary=[]
    for zone in ids:
        selected=[r for r in rows if r['zone']==zone]
        i=math.fsum(r['inflow'] for r in selected); o=math.fsum(r['outflow'] for r in selected)
        summary.append(dict(zone=zone,inflow=i,outflow=o,net=i-o,percent_discrepancy=200*(i-o)/(i+o) if i+o else None))
    return dict(components=rows,transfers=[dict(from_zone=a,to_zone=b,rate=q) for (a,b),q in sorted(transfers.items())],totals=summary)


def classic_edges(src,index,z,active):
    nodes=np.arange(z.size).reshape(z.shape)
    for name,axis in zip(FACE_TERMS,(2,1,0)):
        l=[slice(None)]*3; r=l.copy(); l[axis]=slice(None,-1); r[axis]=slice(1,None); l=tuple(l); r=tuple(r)
        if name not in src.get_terms(index):
            if np.any((z[l]!=z[r]) & active[l] & active[r]): raise BudgetFormatError(f'Missing {name}')
            continue
        yield nodes[l].ravel(),nodes[r].ravel(),src.read_term(index,name)[l].ravel()


def choose_step(src,totim):
    if totim is None:
        if len(src.keys)!=1:
            examples=', '.join(str(src.totim(i)) for i in range(min(10,len(src.keys))))
            raise BudgetFormatError('Specify --totim for multi-step CBC; saved times include: '+examples)
        return 0
    matches=[i for i in range(len(src.keys)) if src.totim(i) is not None and math.isclose(src.totim(i),totim,rel_tol=1e-7,abs_tol=1e-7)]
    if len(matches)!=1: raise BudgetFormatError('Requested TOTIM missing or ambiguous in CBC')
    return matches[0]


def calculate(project,zones,*,pmwin=False,totim=None,grb=None):
    if pmwin:
        from pump_viewer.io.pmwin.adapter import PmwinAdapter
        ds=PmwinAdapter(project).load()
    else:
        from pump_viewer.io.modflow.legacy_adapter import load_modflow_project
        ds=load_modflow_project(project)
    src=None
    try:
        shape=ds.grid.shape; active=ds.boundaries.ibound!=0
        z=load_zones(zones,shape) if isinstance(zones,(str,Path)) else zones_array(zones,shape)
        if np.any(z[~active]!=0): raise BudgetFormatError('Inactive cells must have zone 0')
        bp=BudgetProject.from_dataset(ds); src=bp.cbc
        if src is None: raise BudgetFormatError('No readable CBC: '+'; '.join(bp.errors))
        index=choose_step(src,totim)
        if ds.metadata.source_format=='mf6':
            from flopy.mf6.utils import MfGrdFile
            candidates=[Path(p) for p in ds.metadata.source_files if str(p).lower().endswith('.dis')]
            if grb is None:
                if len(candidates)!=1: raise BudgetFormatError('Specify --grb (matching DIS binary grid)')
                grb=str(candidates[0])+'.grb'
            g=MfGrdFile(str(grb))
            if str(g.grid_type).upper()!='DIS' or tuple(g.shape)!=shape:
                raise BudgetFormatError('GRB grid does not match DIS shape')
            # Reject stale geometry; a same-geometry GRB still must come from this run.
            for actual, expected in [(g.delr,ds.grid.delr),(g.delc,ds.grid.delc),(g.top,ds.grid.top),(g.bot,ds.grid.botm)]:
                a,b=np.asarray(actual).ravel(),np.asarray(expected).ravel()
                if a.shape!=b.shape or not np.allclose(a,b,rtol=1e-10,atol=1e-8):
                    raise BudgetFormatError('GRB geometry differs from DIS')
            grb_active=np.ones(shape,bool) if g.idomain is None else np.asarray(g.idomain)>0
            if not np.array_equal(grb_active.ravel(),active.ravel()):
                raise BudgetFormatError('GRB IDOMAIN differs from DIS')
            entries=src._entries[src._key(index)]
            ids=entries.get('FLOW-JA-FACE',[])
            if len(ids)!=1: raise BudgetFormatError('Expected exactly one FLOW-JA-FACE record')
            records=src._file.get_data(idx=ids[0])
            if len(records)!=1: raise BudgetFormatError('Missing FLOW-JA-FACE array')
            edges=[mf6_edges(g.ia,g.ja,records[0],math.prod(shape))]
            def external():
                for name, indices in entries.items():
                    if name in DIAGNOSTICS: continue
                    if name not in TERMS: raise BudgetFormatError(f'Unsupported CBC term {name}')
                    for i in indices:
                        records=src._file.get_data(idx=i)
                        if not records: raise BudgetFormatError(f'Missing CBC record {i}')
                        for data in records:
                            n,q=external_entries(data,shape); yield name,n,q
            result=aggregate(z,active,edges,external())
        else:
            if grb: raise BudgetFormatError('--grb is MF6 only')
            unsupported=set(src.get_terms(index))-set(FACE_TERMS)-CLASSIC_TERMS
            if unsupported: raise BudgetFormatError('Unsupported classic CBC terms: '+', '.join(sorted(unsupported)))
            if not set(src.get_terms(index)) & CLASSIC_TERMS: raise BudgetFormatError('No supported classic source/sink terms')
            # Classic CBC uses directional face arrays and existing gross-term reader.
            # Use aggregate for transfers; retain list-entry gross flows via gross_term.
            result=aggregate(z,active,classic_edges(src,index,z,active),[])
            for t in result['totals']:
                for name in src.get_terms(index):
                    if name in FACE_TERMS: continue
                    term=src.gross_term(index,name,z==t['zone'])
                    row=dict(zone=t['zone'],component=name,inflow=term.inflow,outflow=term.outflow,net=term.inflow-term.outflow)
                    result['components'].append(row)
                    t['inflow']+=term.inflow; t['outflow']+=term.outflow
                i,o=t['inflow'],t['outflow']; t.update(net=i-o,percent_discrepancy=200*(i-o)/(i+o) if i+o else None)
        unit=ds.metadata.time_unit
        result.update(source_format=ds.metadata.source_format,cbc=str(src.path),grid_binary=str(grb) if grb else None,totim=src.totim(index),kstp=src.keys[index][0]+1,kper=src.keys[index][1]+1,
                      length_unit=ds.metadata.length_unit,time_unit=getattr(unit,'value',str(unit)),
                      warning='Saved CBC rate terms only; completeness not verified. Zone 0 is unassigned active domain, not an external boundary. Constant-head terms are saved net cell rates, not reconstructed gross boundary rates.')
        return result
    finally:
        if src is not None: src.close()
        ds.close()


def render(result,target):
    from matplotlib.figure import Figure
    from matplotlib.backends.backend_agg import FigureCanvasAgg
    fig=Figure(figsize=(9,5),layout='constrained'); canvas=FigureCanvasAgg(fig); ax=fig.add_subplot()
    rows=result['totals']; x=np.arange(len(rows)); ax.bar(x-.2,[r['inflow'] for r in rows],.4,label='IN'); ax.bar(x+.2,[r['outflow'] for r in rows],.4,label='OUT')
    ax.set_xticks(x,[str(r['zone']) for r in rows]); ax.set_xlabel('Zone'); ax.set_ylabel('Volume / model time unit'); ax.set_title(f'Saved CBC zonal rates — TOTIM {result["totim"]}'); ax.legend(); canvas.print_png(target)


def export(result,directory):
    p=Path(directory); p.mkdir(parents=True,exist_ok=True)
    for name,fields in [('components',['zone','component','inflow','outflow','net']),('transfers',['from_zone','to_zone','rate']),('totals',['zone','inflow','outflow','net','percent_discrepancy'])]:
        with (p/f'{name}.csv').open('w',newline='',encoding='utf-8') as f:
            w=csv.DictWriter(f,fieldnames=fields); w.writeheader(); w.writerows(result[name])
    (p/'zonebudget.json').write_text(json.dumps(result,indent=2,allow_nan=False)+'\n',encoding='utf-8'); render(result,p/'zonebudget.png')
