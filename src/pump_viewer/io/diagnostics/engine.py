"""Screen saved states, not a physical validation or a solver certification."""
from contextlib import ExitStack
from dataclasses import replace
from pathlib import Path
import math
import re
import numpy as np
from pump_viewer.analysis.work import checkpoint
from pump_viewer.io.modflow.scenario_compare import saved_index
from pump_viewer.io.gis.contours import structured_polygons

FLAGS = ('dry', 'noflow', 'missing', 'nonfinite', 'newly_dry', 'above_top', 'below_bottom', 'high_gradient')


def marker(raw, value):
    if value is None: return np.zeros(raw.shape, bool)
    with np.errstate(over='ignore'):
        return (raw == value) | (raw == float(np.float32(value)))


def classify(head, active, top, bottom, hdry, hnoflo, previous=None, tolerance=1e-6):
    a=np.ma.asarray(head); raw=np.asarray(a.data, float); active=np.asarray(active, bool)
    if not (raw.shape==active.shape==top.shape==bottom.shape): raise ValueError('Geometry/head shape mismatch')
    masked=np.ma.getmaskarray(a)
    dry=active & marker(raw,hdry) & ~masked
    noflow=active & marker(raw,hnoflo) & ~masked & ~dry
    nonfinite=active & ~np.isfinite(raw) & ~masked
    missing=active & masked
    valid=active & ~(dry|noflow|nonfinite|missing)
    flags=dict(dry=dry,noflow=noflow,missing=missing,nonfinite=nonfinite,
               newly_dry=dry & previous if previous is not None else np.zeros(raw.shape,bool),
               above_top=valid & (raw>top+tolerance),below_bottom=valid & (raw<bottom-tolerance))
    return raw,valid,flags


def horizontal_edges(g, binary=None):
    """Unique horizontal neighbouring cells; no diagonal or interlayer edge."""
    if binary is not None:
        ia,ja=np.asarray(binary.ia),np.asarray(binary.ja); n=g.shape[1]; size=math.prod(g.shape)
        if ia.shape!=(size+1,) or ia[0]!=0 or ia[-1]!=len(ja) or np.any(np.diff(ia)<0) or np.any((ja<0)|(ja>=size)):
            raise ValueError('Invalid DISV GRB connectivity')
        a=np.repeat(np.arange(size),np.diff(ia)); keep=(a<ja)&(a//n==ja//n); a,b=a[keep],ja[keep]
        distance=np.linalg.norm(g.centers[a%n]-g.centers[b%n],axis=1)
    else:
        k,r,c=g.shape; ids=np.arange(k*r*c).reshape(g.shape)
        a=np.concatenate([ids[:,:,:-1].ravel(),ids[:,:-1,:].ravel()]); b=np.concatenate([ids[:,:,1:].ravel(),ids[:,1:,:].ravel()])
        dx=(g.delr[:-1]+g.delr[1:])/2; dy=(g.delc[:-1]+g.delc[1:])/2
        distance=np.concatenate([np.broadcast_to(dx,(k,r,c-1)).ravel(),np.broadcast_to(dy[None,:,None],(k,r-1,c)).ravel()])
    if not np.isfinite(distance).all() or np.any(distance<=0): raise ValueError('Invalid horizontal centre distance')
    return a,b,distance


def gradients(raw,valid,edges):
    a,b,d=edges; v=valid.ravel(); h=raw.ravel(); use=v[a]&v[b]; a,b,d=a[use],b[use],d[use]
    q=np.abs(h[a]-h[b])/d; result=np.full(h.shape,-np.inf)
    np.maximum.at(result,a,q); np.maximum.at(result,b,q)
    result[~np.isfinite(result)]=np.nan
    return result.reshape(raw.shape),int(len(q))


_FAILURE=re.compile(r'FAILED\s+TO\s+CONVERGE|FAILURE\s+TO\s+CONVERGE|FAILED\s+TO\s+MEET\s+(?:SOLVER\s+)?CONVERGENCE\s+CRITERIA|CONVERGENCE\s+FAILURE|DID\s+NOT\s+CONVERGE|NON[- ]CONVERGENCE|ABNORMAL\s+TERMINATION|SIMULATION\s+TERMINATED\s+WITH\s+ERROR',re.I)
_STEP=re.compile(r'TIME\s+STEP\s*[:=]?\s*(\d+).*?STRESS\s+PERIOD\s*[:=]?\s*(\d+)',re.I)


def solver_diagnostics(listings,csvs,threshold):
    from pump_viewer.io.runner.engine import convergence
    findings=[]; scanned=[]; warnings=[]
    for path in listings:
        path=Path(path); key=None
        try:
            with path.open(errors='replace') as f:
                for i,line in enumerate(f,1):
                    if i%10000==0: checkpoint()
                    m=_STEP.search(line)
                    if m: key=(int(m[1]),int(m[2]))
                    if _FAILURE.search(line) and not re.search(r'NO\s+(?:CONVERGENCE\s+FAILURE|NON[- ]CONVERGENCE)|0\s+CONVERGENCE\s+FAILURE',line,re.I):
                        findings.append(dict(code='solver_failure_message',severity='error',file=str(path),line=i,message=line.strip()[:500],kstp=key[0] if key else None,kper=key[1] if key else None))
            scanned.append(str(path))
        except OSError as e: warnings.append(str(e))
    series=convergence([Path(p) for p in csvs],[Path(p) for p in listings]); steps=[]
    for s in series:
        last={}
        for p in s['points']: last[(p['kstp'],p['kper'])]=p
        for p in last.values():
            steps.append(dict(series=s['name'],metric=s['metric'],**p))
            if s['metric']=='outer_dvmax' and abs(p['value'])>threshold:
                findings.append(dict(code='outer_dvmax_screen',severity='warning',file=s['name'],kstp=p['kstp'],kper=p['kper'],value=p['value'],message='Last recorded outer change exceeds screening threshold; not proof of solver failure'))
    if not series: warnings.append('No recognized iteration records; numerical convergence history unknown')
    if not scanned: warnings.append('No readable listing scanned for explicit failure messages')
    return dict(findings=findings,steps=steps,listings=scanned,warnings=warnings,outer_dvmax_threshold=threshold)


def budget_rows(ds,disv):
    from pump_viewer.io.budget.service import BudgetProject,ZoneBudgetService
    from pump_viewer.io.budget.mf6 import MF6BudgetSource
    rows=[]; warnings=[]
    with ExitStack() as stack:
        try:
            if disv:
                if not ds.cbc or not ds.cbc.is_file(): return [],['No saved DISV CBC']
                src=MF6BudgetSource(ds.cbc,ds.grid.shape,ds.times,ds.deltas); stack.callback(src.close)
                service=ZoneBudgetService(src); keys=src.keys
                get=lambda i,k:service.record(i); source=lambda r:'cbc'
                warnings.append('MF6 saved CBC terms only; completeness not verified against listing')
            else:
                bp=BudgetProject.from_dataset(ds)
                if bp.cbc: stack.callback(bp.cbc.close)
                keys=bp.keys; warnings.extend(bp.errors); get=lambda i,k:bp.record(k)
                source=lambda r:'listing' if bp.listing and r.source==str(bp.listing.path) else 'cbc'
            for i,k in enumerate(keys):
                checkpoint('Checking saved water budgets…')
                try:
                    r=get(i,k); a,b,d,p=r.rate_totals
                    rows.append(dict(kstp=k[0]+1,kper=k[1]+1,totim=r.totim,inflow=a,outflow=b,difference=d,percent_discrepancy=p,source=source(r)))
                except (ValueError,OSError) as e: warnings.append(f'Step {k}: {e}')
        except (ValueError,OSError,ImportError) as e: warnings.append(str(e))
    if not rows: warnings.append('No readable saved domain budget; discrepancy unknown')
    return rows,warnings


def evaluate(project, *, pmwin=False, disv=False, time=None, layer=1, gradient=1., discrepancy=1., outer=0.001, listing=(), ims_csv=(), dataset=None, hdry_override=None, hnoflo_override=None, georef=None):
    """One selected saved state across all layers; budgets and solver history across saved steps."""
    if pmwin and disv: raise ValueError('DISV requires MF6')
    if georef and not pmwin: raise ValueError('Georef JSON is for PMWIN only')
    if not all(math.isfinite(x) and x>0 for x in (gradient,discrepancy,outer)): raise ValueError('Thresholds must be positive finite values')
    from pump_viewer.io.modflow import load_modflow_project
    from pump_viewer.io.pmwin import PmwinAdapter
    from pump_viewer.io.modflow.disv import Project
    with ExitStack() as stack:
        ds=dataset
        if ds is None:
            ds=Project(project) if disv else PmwinAdapter(project).load() if pmwin else load_modflow_project(project)
            stack.callback(ds.close)
        g=ds.grid; axis=ds.head.time_axis if disv else ds.heads.time_axis
        if not 1<=layer<=g.shape[0]: raise ValueError('Layer outside grid')
        i=len(axis)-1 if time is None else saved_index(axis,time); t=axis.by_index(i)
        active=g.active if disv else ds.boundaries.ibound!=0
        hdry,hnoflo=(-1e30,1e30) if disv else (ds.metadata.hdry,ds.metadata.hnoflo)
        if hdry_override is not None: hdry=float(hdry_override)
        if hnoflo_override is not None: hnoflo=float(hnoflo_override)
        if any(x is not None and not math.isfinite(x) for x in (hdry,hnoflo)): raise ValueError('Head markers must be finite')
        if hdry is not None and hdry==hnoflo: raise ValueError('HDRY and HNOFLO must differ')
        top=np.stack([g.layer_top(k) for k in range(g.shape[0])]); bottom=g.botm
        read=lambda idx:ds.head.read_frame(idx).reshape(g.shape) if disv else ds.get_heads(idx)
        previous=None
        if i:
            _,previous,_=classify(read(i-1),active,top,bottom,hdry,hnoflo)
        raw,valid,flags=classify(read(i),active,top,bottom,hdry,hnoflo,previous)
        grad,nedges=gradients(raw,valid,horizontal_edges(g,ds.binary if disv else None)); flags['high_gradient']=valid&(grad>gradient)
        if disv:
            polys,centers=g.polygons,g.centers; ids=tuple(dict(cell2d=j+1) for j in range(g.shape[1])); origin=g.origin; crs=g.crs
        else:
            transform=ds.transform
            if pmwin:
                config=Path(georef) if georef else Path(project)/'pump_viewer_georef.json'
                if georef or config.is_file():
                    from pump_viewer.io.gis.source import settings
                    (x,y,angle),coord=settings(config)
                    transform=replace(transform,x_origin=x,y_origin=y,rotation_deg=angle,crs=coord)
            polys,centers,ids=structured_polygons(g,transform); origin=(transform.x_origin,transform.y_origin,transform.rotation_deg); crs=transform.crs
        counts={k:int(v.sum()) for k,v in flags.items()}; issues=[]
        for k in range(g.shape[0]):
            checkpoint('Locating flagged cells…')
            masks={name:v[k].ravel() for name,v in flags.items()}; anyflag=np.logical_or.reduce(list(masks.values()))
            for j in np.flatnonzero(anyflag):
                code=[name for name,v in masks.items() if v[j]]; h=raw[k].ravel()[j]; q=grad[k].ravel()[j]
                issues.append(dict(layer=k+1,**ids[j],x=float(centers[j,0]),y=float(centers[j,1]),flags=code,severity='error' if any(x in code for x in ('nonfinite','missing','noflow')) else 'warning' if any(x!='above_top' for x in code) else 'info',head=float(h) if valid[k].ravel()[j] else None,gradient=float(q) if np.isfinite(q) else None))
        directory=Path(project) if pmwin else Path(project).parent if Path(project).is_file() else Path(project)
        listings=list(map(Path,listing)) or sorted(p for p in directory.iterdir() if p.is_file() and (p.suffix.lower() in ('.lst','.list') or p.name.lower()=='output.dat'))
        csvs=list(map(Path,ims_csv)) or sorted(p for p in directory.glob('*.csv') if p.is_file() and ('outer' in p.name.lower() or 'ims' in p.name.lower()))
        solver=solver_diagnostics(listings,csvs,outer)
        budgets,bw=budget_rows(ds,disv)
        for r in budgets:
            r['flagged']=r['percent_discrepancy'] is not None and abs(r['percent_discrepancy'])>discrepancy
            r['status']='unknown' if r['percent_discrepancy'] is None else 'warning' if r['flagged'] else 'within_threshold'
        meta=dict(grid='DISV' if disv else 'PMWIN' if pmwin else 'DIS',shape=list(g.shape),origin=list(origin),crs=crs,totim=t.totim,kstp=t.kstp+1,kper=t.kper+1,layer=layer,time_unit=axis.unit.value,active=int(active.sum()),inactive=int((~active).sum()),valid=int(valid.sum()),markers=dict(hdry=hdry,hnoflo=hnoflo,hdry_source='explicit override' if hdry_override is not None else 'model adapter',hnoflo_source='explicit override' if hnoflo_override is not None else 'model adapter'),counts=counts,previous_totim=axis.by_index(i-1).totim if i else None,gradient_edges=nedges,thresholds=dict(horizontal_gradient=gradient,budget_percent=discrepancy,outer_dvmax=outer),issues=issues,budget_steps=budgets,budget_warnings=bw,solver=solver,notes=['Selected state: all layers; map: selected layer. Newly dry means valid at previous saved state and HDRY now.','Above top may be normal in confined aquifers; below bottom is a screening flag, not proof of dryness.','Gradient = absolute head difference / horizontal centre distance for valid neighbouring cells; not Darcy velocity.','Inactive cells excluded from issue counts. Unknown HDRY/HNOFLO markers are not inferred.','Absence of flags is not proof of convergence or model validity.'])
        if hdry is None: meta['notes'].append('HDRY unknown; dry counts are not complete.')
        flags['inactive']=~active  # map-only category; excluded from problem rows and counts
        return meta,polys,flags,raw,valid


def figure(result, flag='all'):
    from matplotlib.figure import Figure
    from matplotlib.collections import PolyCollection
    from matplotlib.patches import Patch
    meta,polys,flags,raw,valid=result; k=meta['layer']-1
    if flag!='all' and flag not in FLAGS: raise ValueError('Unknown diagnostic flag')
    fig=Figure(figsize=(10,6),layout='constrained'); ax=fig.add_subplot(); base=PolyCollection(polys,rasterized=len(polys)>10000,facecolors=['#9ca3af' if b else '#e3e7ea' for b in flags['inactive'][k].ravel()],edgecolors='#a7b0b8',linewidths=.15); ax.add_collection(base)
    colors=dict(dry='#bd5b15',noflow='#7b4ab3',missing='#6b7280',nonfinite='#252525',newly_dry='#db8b00',above_top='#2677b5',below_bottom='#a32038',high_gradient='#d1539b')
    handles=[]
    if flags['inactive'][k].any(): handles.append(Patch(color='#9ca3af',label=f"inactive: {int(flags['inactive'][k].sum())}"))
    for name in reversed(FLAGS):
        if flag!='all' and flag!=name: continue
        ids=np.flatnonzero(flags[name][k].ravel());
        if len(ids):
            ax.add_collection(PolyCollection([polys[j] for j in ids],rasterized=len(ids)>10000,facecolors=colors[name],edgecolors='none')); handles.append(Patch(color=colors[name],label=f'{name}: {len(ids)}'))
    if handles: ax.legend(handles=handles,loc='upper right',fontsize=8)
    ax.text(.01,.01,'Overlapping flags use color priority; JSON retains all flags.',transform=ax.transAxes,fontsize=7,va='bottom',bbox=dict(facecolor='white',alpha=.8,edgecolor='none'))
    ax.autoscale_view(); ax.set_aspect('equal'); ax.set(title=f"Diagnostics — layer {k+1} | TOTIM {meta['totim']:g}",xlabel='X (m)',ylabel='Y (m)')
    return fig
