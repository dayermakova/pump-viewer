"""Read-only DISV postprocessor. Native (layer, cell2d), world XY, SI length.
No rectangular-grid emulation. Convex cells (including collinear edge vertices).
"""
from dataclasses import dataclass
from pathlib import Path
from contextlib import ExitStack
import csv
import json
import math
import numpy as np
from pump_viewer.analysis.work import checkpoint, Cancelled
from .spatial import PolygonIndex
from pump_viewer.analysis.lod import sample_ids
from .mf6_adapter import MF6Error, MF6HeadSource, _mfdata, _output, _reject_ats, simulation_namefile
from .mf6_transport import select_models
from .scenario_compare import stats, saved_index
from pump_viewer.core import TimeUnit
from pump_viewer.io.budget.service import period_times
from pump_viewer.io.budget.mf6 import MF6BudgetSource, DIAGNOSTICS
from pump_viewer.io.budget.zonebudget import aggregate, mf6_edges, choose_step, zones_array
from pump_viewer.io.observations.calibration import metrics, read_obs


def cross(a,b):
    return a[...,0]*b[...,1]-a[...,1]*b[...,0]


def polygon(vertices):
    p=np.asarray(vertices,dtype=float)
    if len(p)>1 and np.array_equal(p[0],p[-1]): p=p[:-1]
    if p.ndim!=2 or p.shape[1]!=2 or len(p)<3 or not np.isfinite(p).all():
        raise ValueError('Invalid DISV polygon')
    # Work in translated coordinates for large GIS offsets.
    v=p-p[0]; scale=max(float(np.ptp(v,axis=0).max()),1e-12); v=v/scale
    area=float(cross(v,np.roll(v,-1,axis=0)).sum())
    if abs(area)<1e-12: raise ValueError('Degenerate DISV polygon')
    if area<0: p=p[::-1]; v=v[::-1]
    e=np.roll(v,-1,axis=0)-v
    if np.any(np.linalg.norm(e,axis=1)<1e-12) or np.any(cross(e,np.roll(e,-1,axis=0)) < -1e-10):
        raise ValueError('MVP-09 requires convex, nondegenerate DISV polygons')
    # A consistently oriented local turn alone is insufficient for self intersections.
    for i in range(len(v)):
        if np.any(cross(e[i],v-v[i]) < -1e-10): raise ValueError('Non-convex or self-intersecting DISV cell')
    return p.copy()


def clip_segment(p,a,b):
    """Closed convex polygon interval along a finite segment, or None."""
    a,b=np.asarray(a,float),np.asarray(b,float); d=b-a
    lo,hi=0.,1.
    for x,y in zip(p,np.roll(p,-1,axis=0)):
        edge=y-x; c=float(cross(edge,a-x)); s=float(cross(edge,d))
        tol=1e-10*max(1.,np.linalg.norm(edge)*np.linalg.norm(d))
        if abs(s)<=tol:
            if c < -tol: return None
        elif s>0: lo=max(lo,-c/s)
        else: hi=min(hi,-c/s)
        if lo>hi: return None
    return (lo,hi) if hi-lo>1e-10 else None


@dataclass
class Grid:
    polygons: tuple
    centers: np.ndarray
    top: np.ndarray
    botm: np.ndarray
    domain: np.ndarray
    origin: tuple=(0.,0.,0.)
    crs: str | None=None

    def __post_init__(self):
        normalized=[]
        for i,p in enumerate(self.polygons):
            if i%1024==0: checkpoint()
            normalized.append(polygon(p))
        self.polygons=tuple(normalized)
        self._spatial_index=None
        for p in self.polygons: p.flags.writeable=False
        self.centers=np.asarray(self.centers,float); self.top=np.asarray(self.top,float).reshape(-1)
        self.botm=np.asarray(self.botm,float); self.domain=np.asarray(self.domain)
        n=len(self.polygons)
        if self.botm.ndim!=2 or self.botm.shape[1]!=n or self.domain.shape!=self.botm.shape or self.top.shape!=(n,) or self.centers.shape!=(n,2): raise ValueError('DISV array shape mismatch')
        if not all(np.isfinite(v).all() for v in (self.top,self.botm,self.centers)) or not np.isin(self.domain,[-1,0,1]).all(): raise ValueError('Invalid elevations, centers or IDOMAIN')
        tops=np.vstack((self.top,self.botm[:-1]))
        if np.any(tops<self.botm) or np.any((tops<=self.botm)&(self.domain>0)): raise ValueError('Invalid DISV thickness')

    @property
    def shape(self): return self.botm.shape
    @property
    def active(self): return self.domain>0
    def layer_top(self,k): return self.top if k==0 else self.botm[k-1]
    def compatible(self,b,*,mask=False):
        if self.shape!=b.shape or self.origin!=b.origin or self.crs!=b.crs or not all(np.array_equal(a,c) for a,c in zip(self.polygons,b.polygons)) or not all(np.array_equal(getattr(self,n),getattr(b,n)) for n in ('centers','top','botm')) or (mask and not np.array_equal(self.domain,b.domain)):
            raise ValueError('DISV geometry / ordering / transform mismatch')
    @property
    def spatial_index(self):
        if self._spatial_index is None: self._spatial_index=PolygonIndex(self.polygons)
        return self._spatial_index
    def locate(self,x,y):
        q=np.array([x,y],float)
        if not np.isfinite(q).all(): raise ValueError('Nonfinite probe')
        ids=[]
        for i in self.spatial_index.point(q):
            p=self.polygons[i]
            edge=np.roll(p,-1,axis=0)-p
            if np.all(cross(edge,q-p)>=-1e-9*np.maximum(1.,np.linalg.norm(edge,axis=1))): ids.append(i)
        if len(ids)!=1: raise ValueError(f'Probe outside grid or ambiguous boundary ({len(ids)} cells)')
        return ids[0]
    def intervals(self,a,b):
        a,b=np.asarray(a,float),np.asarray(b,float); length=float(np.linalg.norm(b-a))
        if not np.isfinite(length) or length<=0: raise ValueError('Invalid section line')
        hits=sorted((r[0]*length,r[1]*length,i) for i in self.spatial_index.segment(a,b) if (r:=clip_segment(self.polygons[i],a,b)) is not None)
        if not hits: raise ValueError('Section misses grid')
        if any(c[0]<d[1]-1e-7*max(1.,length) for d,c in zip(hits,hits[1:])): raise ValueError('Section overlaps cell boundary; offset the line slightly')
        return hits


def package_grid(model):
    dis=model.get_package('DISV')
    if dis is None or dis.package_type.lower()!='disv': raise MF6Error('Expected DISV model')
    if str(_mfdata(dis,'length_units')).lower() not in ('meters','metres'): raise MF6Error('DISV requires LENGTH_UNITS METERS')
    mg=model.modelgrid; n=int(_mfdata(dis,'ncpl')); l=int(_mfdata(dis,'nlay'))
    raw=dis.idomain.array; domain=np.ones((l,n),int) if raw is None else np.asarray(raw).reshape(l,n)
    g=Grid(tuple(mg.get_cell_vertices(i) for i in range(n)),np.column_stack((mg.xcellcenters,mg.ycellcenters)),dis.top.array,np.asarray(dis.botm.array).reshape(l,n),domain,(float(mg.xoffset),float(mg.yoffset),float(mg.angrot)))
    from pump_viewer.io.gis.source import package_crs
    g.crs=package_crs(dis,mg)
    return dis,g


def validate_grb(g,b):
    if str(b.grid_type).upper()!='DISV' or (int(b.nlay),int(b.ncpl))!=g.shape: raise ValueError('GRB grid type/shape mismatch')
    mg=b.modelgrid
    other=Grid(tuple(mg.get_cell_vertices(i) for i in range(g.shape[1])),np.column_stack((mg.xcellcenters,mg.ycellcenters)),np.asarray(b.top),np.asarray(b.bot).reshape(g.shape),np.ones(g.shape,int) if b.idomain is None else np.asarray(b.idomain).reshape(g.shape),(float(mg.xoffset),float(mg.yoffset),float(mg.angrot)))
    # GRB may start a polygon at a different vertex; compare cyclic order.
    if other.shape!=g.shape or not np.allclose(other.origin,g.origin,rtol=0,atol=1e-8): raise ValueError('GRB transform mismatch')
    for a,c in zip(g.polygons,other.polygons):
        if a.shape!=c.shape or not any(np.allclose(a,np.roll(c,j,axis=0),rtol=0,atol=1e-8) for j in range(len(c))): raise ValueError('GRB polygon mismatch')
    for key in ('centers','top','botm'):
        if not np.allclose(getattr(g,key),getattr(other,key),rtol=0,atol=1e-8): raise ValueError(f'GRB {key} mismatch')
    if not np.array_equal(g.domain,other.domain): raise ValueError('GRB IDOMAIN mismatch')


class Project:
    def __init__(self,path,grb=None):
        import flopy
        self.stack=ExitStack(); self.path=simulation_namefile(path)
        if self.path is None or not self.path.is_file(): raise MF6Error('Select mfsim.nam')
        try:
            checkpoint("Loading DISV input packages…")
            sim=flopy.mf6.MFSimulation.load(sim_ws=str(self.path.parent),verbosity_level=0,strict=True,lazy_io=True)
            checkpoint("Validating DISV polygons…")
            model,transport=select_models(sim); dis,self.grid=package_grid(model)
            allowed={'disv','ic','npf','sto','oc','chd','wel','drn','ghb','riv','rch','rcha','evt','evta','obs','hfb','nam'}
            bad={p.package_type.lower() for p in model.packagelist}-allowed
            if bad: raise MF6Error('Unsupported GWF packages: '+', '.join(sorted(bad)))
            _reject_ats(sim.tdis); self.unit=TimeUnit(str(_mfdata(sim.tdis,'time_units')).lower())
            if self.unit==TimeUnit.UNKNOWN: raise MF6Error('Explicit TDIS time units required')
            periods=tuple((float(r[0]),int(r[1]),float(r[2])) for r in _mfdata(sim.tdis,'perioddata')); self.times,self.deltas=period_times(periods)
            directory=Path(model.model_ws).resolve(); self.grb=Path(grb).resolve() if grb else directory/(dis.filename+'.grb')
            from flopy.mf6.utils import MfGrdFile
            checkpoint("Checking binary grid…")
            self.binary=MfGrdFile(str(self.grb)); validate_grb(self.grid,self.binary)
            from pump_viewer.io.gis.source import crs_text
            self.grid.crs=self.grid.crs or crs_text(getattr(self.binary,'crs',None))
            oc=model.get_package('OC'); self.cbc=_output(oc,'budget_filerecord',directory,False)
            checkpoint("Indexing saved heads and concentration…")
            self.head=self._source(_output(oc,'head_filerecord',directory,True),'HEAD')
            self.concentration=None; self.component=None; self.transport_warning=None
            if transport is not None:
                try:
                    _,tg=package_grid(transport)
                    # GWT may omit CRS even when its matching GWF defines it.
                    if tg.crs is None: tg.crs=self.grid.crs
                    self.grid.compatible(tg,mask=True)
                    ucn=_output(transport.get_package('OC'),'concentration_filerecord',Path(transport.model_ws),True)
                    self.concentration=self._source(ucn,'CONCENTRATION'); self.component=transport.name
                except Cancelled: raise
                except Exception as e: self.transport_warning=str(e)
        except BaseException:
            self.stack.close(); raise
    def _source(self,path,text):
        # DISV binary head records have NROW=1, NCOL=NCPL. This is only the
        # binary storage layout; all geometry and public indices are native 2D.
        l,n=self.grid.shape
        src=MF6HeadSource(path,nlay=l,nrow=1,ncol=n,expected_text=text,time_unit=self.unit,strict=True)
        self.stack.callback(src.close); src.validate_index((l,1,n))
        for p in src.time_axis.points:
            if (p.kstp,p.kper) not in self.times or not math.isclose(p.totim,self.times[p.kstp,p.kper],rel_tol=1e-7,abs_tol=1e-7): raise MF6Error('Saved binary time inconsistent with TDIS')
        return src
    def close(self): self.stack.close()
    def __enter__(self): return self
    def __exit__(self,*args): self.close()
    def source(self,kind):
        if kind=='concentration':
            if self.concentration is None: raise ValueError('GWT unavailable: '+str(self.transport_warning or 'no saved output'))
            return self.concentration
        if kind in ('head','drawdown'): return self.head
        raise ValueError('Unknown quantity')
    def read_layer(self,kind,time,layer):
        s=self.source(kind); idx=saved_index(s.time_axis,time)
        a=np.ma.asarray(s.read_layer(idx,layer)).reshape(self.grid.shape[1])
        v=np.asarray(np.ma.getdata(a),float)
        return np.ma.array(v,mask=np.ma.getmaskarray(a)|~(self.grid.domain[layer]>0)|~np.isfinite(v)|(np.abs(v)>=1e29))
    def read(self,kind,time):
        s=self.source(kind); idx=saved_index(s.time_axis,time)
        a=np.ma.asarray(s.read_frame(idx)).reshape(self.grid.shape)
        v=np.asarray(np.ma.getdata(a),float); mask=np.ma.getmaskarray(a)|~self.grid.active|~np.isfinite(v)|(np.abs(v)>=1e29)
        return np.ma.array(v,mask=mask)
    def values_layer(self,kind,time,layer,baseline=None,baseline_time=None):
        a=self.read_layer(kind,time,layer)
        if kind!="drawdown": return a
        if not baseline: raise ValueError("Drawdown requires an explicit DISV reference project")
        with Project(baseline) as b:
            self.grid.compatible(b.grid)
            if self.unit!=b.unit: raise ValueError("Reference time units differ")
            if baseline_time is None:
                if len(b.head.time_axis)!=1: raise ValueError("Specify --baseline-time for multi-state reference")
                baseline_time=b.head.time_axis.by_index(0).totim
            return b.read_layer("head",baseline_time,layer)-a
    def values(self,kind,time,baseline=None,baseline_time=None):
        a=self.read(kind,time)
        if kind!='drawdown': return a
        if not baseline: raise ValueError('Drawdown requires an explicit DISV reference project')
        with Project(baseline) as b:
            self.grid.compatible(b.grid)
            if self.unit!=b.unit: raise ValueError('Reference time units differ')
            if baseline_time is None:
                if len(b.head.time_axis)!=1: raise ValueError('Specify --baseline-time for multi-state reference')
                baseline_time=b.head.time_axis.by_index(0).totim
            return b.read('head',baseline_time)-a


def compare(a,b,kind,time,baseline_a=None,baseline_b=None,baseline_time=None,component=None):
    a.grid.compatible(b.grid)
    if a.unit!=b.unit: raise ValueError('Scenario time units differ')
    if kind=='concentration' and (not a.component or a.component!=b.component or (component and component!=a.component)):
        raise ValueError('GWT component mismatch; verify species and concentration units')
    v=b.values(kind,time,baseline_b,baseline_time)-a.values(kind,time,baseline_a,baseline_time)
    if not v.count(): raise ValueError('No jointly valid cells')
    return v


def compare_layer(a,b,kind,time,layer,baseline_a=None,baseline_b=None,baseline_time=None,component=None):
    a.grid.compatible(b.grid)
    if a.unit!=b.unit: raise ValueError('Scenario time units differ')
    if kind=='concentration' and (not a.component or a.component!=b.component or (component and component!=a.component)):
        raise ValueError('GWT component mismatch; verify species and concentration units')
    v=b.values_layer(kind,time,layer,baseline_b,baseline_time)-a.values_layer(kind,time,layer,baseline_a,baseline_time)
    if not v.count(): raise ValueError('No jointly valid cells in selected layer')
    return v


def zonebudget(p,zones,time):
    from pump_viewer.io.budget.zonebudget import external_entries
    if not p.cbc or not p.cbc.is_file(): raise ValueError('Missing saved CBC')
    if isinstance(zones,(str,Path)):
        path=Path(zones)
        if path.suffix.lower()=='.npy': z=np.load(path,allow_pickle=False)
        else:
            z=np.full(p.grid.shape,-1,dtype=np.int64)
            with path.open(newline='',encoding='utf-8-sig') as f:
                r=csv.DictReader(f)
                if set(r.fieldnames or [])!={'layer','cell2d','zone'}: raise ValueError('CSV requires layer,cell2d,zone')
                for row in r:
                    k,i=int(row['layer'])-1,int(row['cell2d'])-1
                    if not (0<=k<z.shape[0] and 0<=i<z.shape[1]) or z[k,i]!=-1: raise ValueError('Invalid or duplicate zone cell')
                    value=int(row['zone'])
                    if not 0<=value<=2147483647: raise ValueError('Invalid zone ID')
                    z[k,i]=value
    else: z=zones
    z=zones_array(z,p.grid.shape)
    src=MF6BudgetSource(p.cbc,p.grid.shape,p.times,p.deltas)
    try:
        i=choose_step(src,time); entries=src._entries[src._key(i)]
        ids=entries.get('FLOW-JA-FACE',[])
        if len(ids)!=1: raise ValueError('Expected exactly one FLOW-JA-FACE')
        flow=src._file.get_data(idx=ids[0]);
        if len(flow)!=1: raise ValueError('Missing FLOW-JA-FACE')
        edge=mf6_edges(p.binary.ia,p.binary.ja,flow[0],z.size)
        external=[]
        for name,ids in entries.items():
            if name in DIAGNOSTICS: continue
            for index in ids:
                data=src._file.get_data(idx=index)
                if not data: raise ValueError('Missing CBC term '+name)
                for d in data:
                    # Dense DISV arrays may have binary storage dimension 1.
                    if d.dtype.names is None:
                        if d.shape not in (p.grid.shape,(p.grid.shape[0],1,p.grid.shape[1])): raise ValueError('Unexpected DISV CBC dense shape')
                        d=d.reshape(p.grid.shape)
                    n,q=external_entries(d,p.grid.shape); external.append((name,n,q))
        result=aggregate(z,p.grid.active,[edge],external)
        result.update(source_format='mf6-disv',cbc=str(p.cbc),grid_binary=str(p.grb),totim=src.totim(i),kstp=src.keys[i][0]+1,kper=src.keys[i][1]+1,length_unit='metres',time_unit=p.unit.value,warning='Saved CBC rates only. Zone 0 is unassigned; completeness not verified against listing.')
        return result
    finally: src.close()


def calibration(p,path,obs=None):
    rows=[]; seen=set(); sites={}; grouped={}
    with open(path,newline='',encoding='utf-8-sig') as f:
        r=csv.DictReader(f)
        if not {'id','layer','cell2d','totim','observed'}<=set(r.fieldnames or []): raise ValueError('CSV requires id,layer,cell2d,totim,observed')
        for x in r:
            name=x['id'].strip(); k,i=int(x['layer'])-1,int(x['cell2d'])-1; t,o=float(x['totim']),float(x['observed'])
            if not name or not (0<=k<p.grid.shape[0] and 0<=i<p.grid.shape[1]) or not math.isfinite(t) or not math.isfinite(o) or abs(o)>=1e29: raise ValueError('Invalid observation')
            key=name.casefold(),t
            if key in seen or sites.setdefault(key[0],(k,i))!=(k,i): raise ValueError('Duplicate observation or site changes cell')
            seen.add(key); row=dict(id=name,layer=k+1,cell2d=i+1,totim=t,observed=o,calculated=None,residual=None,status='unsaved_time'); rows.append(row)
            try: idx=saved_index(p.head.time_axis,t)
            except ValueError: continue
            grouped.setdefault(idx,[]).append((k,i,row))
    if not rows: raise ValueError('No observations')
    native=read_obs(obs) if obs else None
    for idx,items in grouped.items():
        a=p.read('head',p.head.time_axis.by_index(idx).totim)
        for k,i,row in items:
            if np.ma.is_masked(a[k,i]): row['status']='invalid_cell'; continue
            v=float(a[k,i])
            if native is not None:
                match=[r for t,r in native.items() if math.isclose(t,row['totim'],rel_tol=1e-9,abs_tol=1e-9)]
                if len(match)!=1 or row['id'].casefold() not in match[0]: row['status']='missing_obs_output'; continue
                obsval=match[0][row['id'].casefold()]
                if not math.isfinite(obsval) or abs(obsval)>=1e29: row['status']='invalid_obs_output'; continue
                if not math.isclose(obsval,v,rel_tol=1e-6,abs_tol=1e-5): raise ValueError('OBS differs from saved HEAD')
                v=obsval
            row.update(calculated=v,residual=v-row['observed'],status='ok')
    return rows,dict(statistics=metrics(rows),total=len(rows),excluded=sum(r['status']!='ok' for r in rows),residual_convention='calculated - observed',nrmse_definition='100 * RMSE / range of paired observations',time_unit=p.unit.value,head_unit='m')


def figure_map(grid,values,title,units,diverging=False,*,limits=None):
    from matplotlib.figure import Figure
    from matplotlib.collections import PolyCollection
    from matplotlib import colormaps
    fig=Figure(figsize=(9,6),layout='constrained'); ax=fig.add_subplot()
    v=np.ma.masked_invalid(values); valid=v.compressed()
    if not len(valid): raise ValueError('No valid cells in selected layer')
    cmap=colormaps['RdBu_r' if diverging else 'viridis'].copy(); cmap.set_bad('#bcbcbc')
    coll=PolyCollection(grid.polygons,array=v,cmap=cmap,edgecolors='#65717c',linewidths=.5)
    if limits: coll.set_clim(*limits)
    elif diverging:
        m=float(np.max(np.abs(valid))) or 1.; coll.set_clim(-m,m)
    ax.add_collection(coll); ax.autoscale_view(); ax.set_aspect('equal'); ax.set(xlabel='Model X (m)',ylabel='Model Y (m)',title=title); fig.colorbar(coll,ax=ax,label=units)
    return fig


def figure_section(grid,values,line,title,units,diverging=False):
    from matplotlib.figure import Figure
    from matplotlib.collections import PolyCollection
    from matplotlib import colormaps
    hits=grid.intervals(line[:2],line[2:]); polys=[]; vals=[]
    for a,b,i in hits:
        for k in range(grid.shape[0]):
            t,z=grid.layer_top(k)[i],grid.botm[k,i]
            polys.append([(a,z),(b,z),(b,t),(a,t)]); vals.append(values[k,i] if not np.ma.is_masked(values[k,i]) else np.nan)
    fig=Figure(figsize=(10,5),layout='constrained'); ax=fig.add_subplot(); cmap=colormaps['RdBu_r' if diverging else 'viridis'].copy(); cmap.set_bad('#bcbcbc')
    c=PolyCollection(polys,array=np.ma.masked_invalid(vals),cmap=cmap,edgecolors='#65717c',linewidths=.5)
    if diverging:
        valid=np.ma.masked_invalid(vals).compressed(); lim=float(np.max(np.abs(valid))) if len(valid) else 0.; lim=lim or 1.; c.set_clim(-lim,lim)
    ax.add_collection(c); ax.autoscale_view(); ax.set(xlabel='Distance along line (m)',ylabel='Elevation (m)',title=title); fig.colorbar(c,ax=ax,label=units); return fig


def mesh(grid,values,max_cells=None):
    """One convex prism per active cell, triangulated into VTK wedges.
    Collinear edge vertices are omitted only for tessellation, never map/probe.
    """
    import pyvista as pv
    points=[]; cells=[]; types=[]; scalars=[]; node=[]
    active=grid.active & ~np.ma.getmaskarray(values) & np.isfinite(np.ma.getdata(values))
    ids=sample_ids(active,max_cells)
    for n_selected,node_id in enumerate(ids):
        if n_selected%256==0: checkpoint()
        k,i=divmod(int(node_id),grid.shape[1]); p=grid.polygons[i]
        # Remove collinear vertices before fan triangulation.
        e=np.roll(p,-1,axis=0)-p; prev=np.roll(e,1,axis=0)
        keep=np.abs(cross(prev,e))>1e-12*np.linalg.norm(prev,axis=1)*np.linalg.norm(e,axis=1)
        p=p[keep]; n=len(p); start=len(points)
        points.extend((x,y,grid.botm[k,i]) for x,y in p); points.extend((x,y,grid.layer_top(k)[i]) for x,y in p)
        for j in range(1,n-1):
            cells.extend([6,start,start+j,start+j+1,start+n,start+n+j,start+n+j+1]); types.append(int(pv.CellType.WEDGE)); scalars.append(float(values[k,i])); node.append(k*grid.shape[1]+i+1)
    if not types: raise ValueError('No valid 3D cells')
    out=pv.UnstructuredGrid(np.asarray(cells,dtype=np.int64),np.asarray(types,dtype=np.uint8),np.asarray(points,float)); out.cell_data['value']=scalars; out.cell_data['node']=node; out.field_data['pv_source_cells']=[int(active.sum())]; out.field_data['pv_displayed_cells']=[len(ids)]; return out


def png(fig,target):
    from matplotlib.backends.backend_agg import FigureCanvasAgg
    FigureCanvasAgg(fig).print_png(target)


def jsonfile(path,data):
    Path(path).write_text(json.dumps(data,indent=2,allow_nan=False)+'\n',encoding='utf-8')


def export_calibration(p,rows,meta,directory,time,layer,site=None):
    from matplotlib.figure import Figure
    directory=Path(directory); directory.mkdir(parents=True,exist_ok=True)
    valid=[r for r in rows if r['status']=='ok']; selected=[r for r in valid if r['layer']==layer and math.isclose(r['totim'],time,rel_tol=1e-9,abs_tol=1e-9)]
    if not valid or not selected: raise ValueError('No valid pairs for selected time/layer')
    fig=Figure(figsize=(7,7),layout='constrained'); ax=fig.add_subplot(); x=[r['observed'] for r in valid]; y=[r['calculated'] for r in valid]; lo,hi=min(x+y),max(x+y); pad=max((hi-lo)*.05,.001); ax.scatter(x,y); ax.plot([lo-pad,hi+pad],[lo-pad,hi+pad],'k--'); ax.set(xlim=(lo-pad,hi+pad),ylim=(lo-pad,hi+pad),xlabel='Observed (m)',ylabel='Calculated (m)'); ax.set_aspect('equal'); png(fig,directory/'scatter.png')
    from matplotlib.collections import PolyCollection
    fig=Figure(figsize=(9,6),layout='constrained'); ax=fig.add_subplot(); ax.add_collection(PolyCollection(p.grid.polygons,facecolors='none',edgecolors='#999',linewidths=.5)); xy=p.grid.centers[[r['cell2d']-1 for r in selected]]; e=[r['residual'] for r in selected]; lim=max(map(abs,e)) or 1.; s=ax.scatter(xy[:,0],xy[:,1],c=e,cmap='RdBu_r',vmin=-lim,vmax=lim,edgecolors='k'); ax.autoscale_view(); ax.set_aspect('equal'); ax.set(xlabel='Model X (m)',ylabel='Model Y (m)',title='Residuals'); fig.colorbar(s,ax=ax,label='Calculated − observed (m)'); png(fig,directory/'map.png')
    site=site or valid[0]['id']; series=sorted((r for r in rows if r['id']==site),key=lambda r:r['totim']);
    if not series: raise ValueError('Unknown site')
    fig=Figure(figsize=(9,6),layout='constrained'); ax=fig.add_subplot(); t=[r['totim'] for r in series]; ax.plot(t,[r['observed'] for r in series],'o-',label='Observed'); ax.plot(t,[r['calculated'] if r['calculated'] is not None else np.nan for r in series],'s--',label='Calculated'); ax.legend(); ax.set(xlabel=f'TOTIM ({p.unit.value})',ylabel='Head (m)'); png(fig,directory/'timeseries.png')
    with (directory/'pairs.csv').open('w',newline='',encoding='utf-8') as f:
        w=csv.DictWriter(f,fieldnames=list(rows[0])); w.writeheader(); w.writerows(rows)
    jsonfile(directory/'calibration.json',{**meta,'map_time':time,'map_layer':layer,'series_site':site})
