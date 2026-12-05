"""Particle tracks, endpoint-cell selection and sampled travel-time isochrones."""
from dataclasses import asdict
import csv
import json
from pathlib import Path
import numpy as np
from . import reader


def load(*,pathline=None,timeseries=None,endpoint=None,source='pathline',groups=(),well_node=None,statuses=(),direction=None):
    tracks=reader.pathlines(pathline) if pathline else {}
    samples=reader.timeseries(timeseries) if timeseries else {}
    declared, ends=reader.endpoints(endpoint) if endpoint else (None,{})
    if declared and direction and direction!=declared: raise ValueError('Tracking direction conflicts with endpoint header')
    direction=declared or direction
    if source=='timeseries': tracks=samples
    elif source!='pathline': raise ValueError('Invalid track source')
    if (pathline or timeseries) and not tracks: raise ValueError('Selected track source is missing')
    if not tracks and not ends: raise ValueError('Supply MODPATH output')
    if well_node is not None and (well_node<1 or not ends or not direction): raise ValueError('Well selection needs endpoint file, direction and positive node')
    if statuses and not ends: raise ValueError('Status selection needs endpoint file')
    for key in tracks.keys() & ends.keys():
        pts=tracks[key]; ep=ends[key]
        if any(p.sequence!=ep.start.sequence for p in pts): raise ValueError('Track and endpoint sequence IDs disagree')
        lo,hi=sorted((ep.start.time,ep.end.time)); tol=1e-6*max(1.,abs(lo),abs(hi))
        if any(p.time<lo-tol or p.time>hi+tol for p in pts): raise ValueError('Track clock outside endpoint interval')
    keys=set(tracks)|set(ends)
    if groups: keys={k for k in keys if k[0] in groups}
    if statuses: keys={k for k in keys if k in ends and ends[k].status in statuses}
    if well_node is not None:
        keys={k for k in keys if k in ends and (ends[k].end if direction=='forward' else ends[k].start).node==well_node}
    if not keys: raise ValueError('No particles match selection')
    return dict(tracks={k:tracks[k] for k in sorted(keys) if k in tracks},ends={k:ends[k] for k in sorted(keys) if k in ends},keys=sorted(keys),direction=direction,source=source,well_node=well_node,statuses=list(statuses))


def elapsed(points,ep=None,*,from_well=False,direction=None):
    if not points: return np.empty(0),np.empty((0,3))
    if from_well and ep is None: raise ValueError('Well-referenced travel time requires endpoint')
    origin=(ep.end.time if from_well and direction=='forward' else ep.start.time) if ep else points[0].time
    t=np.abs(np.array([p.time for p in points])-origin)
    order=np.argsort(t,kind='stable')
    xyz=np.array([(p.x,p.y,p.z) for p in points])[order]
    return t[order],xyz


def markers(data,levels):
    """Linear interpolation on saved segments only. Never extrapolate or fill polygons."""
    if any(not np.isfinite(t) or t<0 for t in levels): raise ValueError('Isochrone time must be finite and nonnegative')
    out=[]
    for key,points in data['tracks'].items():
        ep=data['ends'].get(key)
        t,xyz=elapsed(points,ep,from_well=data['well_node'] is not None,direction=data['direction'])
        for level in levels:
            if not len(t) or level<t[0] or level>t[-1]: continue
            j=int(np.searchsorted(t,level))
            if j<len(t) and t[j]==level: pos=xyz[j]
            elif j==0 or j==len(t): continue
            else: pos=xyz[j-1]+(xyz[j]-xyz[j-1])*((level-t[j-1])/(t[j]-t[j-1]))
            out.append(dict(group=key[0],particle=key[1],elapsed=float(level),x=float(pos[0]),y=float(pos[1]),z=float(pos[2])))
    return out


def capture_cells(data):
    """Sampled contributing/reached cells, not a continuous delineation."""
    if data['well_node'] is None: return []
    cells={}
    for e in data['ends'].values():
        node=(e.start if data['direction']=='forward' else e.end).node
        cells.setdefault(node,[]).append(e.duration)
    return [dict(node=n,particles=len(v),min_time=min(v),max_time=max(v),mean_time=sum(v)/len(v)) for n,v in sorted(cells.items())]


def report(data,levels,unit):
    durations=np.asarray([e.duration for e in data['ends'].values()])
    m=markers(data,levels)
    return dict(particles=len(data['keys']),tracks=len(data['tracks']),endpoint_count=len(data['ends']),points=sum(map(len,data['tracks'].values())),groups=sorted({k[0] for k in data['keys']}),direction=data['direction'],source=data['source'],well_node=data['well_node'],status_filter=data['statuses'],time_unit=unit,travel_time={k:float(v) for k,v in [('min',durations.min()),('max',durations.max()),('mean',durations.mean())]} if len(durations) else None,isochrone_counts={str(float(t)):sum(r['elapsed']==t for r in m) for t in levels},sampled_capture_cells=capture_cells(data),warnings=['Endpoint-cell selection is not proof of capture by a specific well/package.', 'Isochrones are sampled markers, not continuous boundaries.', 'Without endpoints, elapsed time is relative to first saved sample.'])


def model_grid(path):
    """Load only MF6 discretization from the supplied model, not flow outputs."""
    import flopy
    path=Path(path).resolve()
    if path.is_dir(): path=path/'mfsim.nam'
    if path.name.lower()!='mfsim.nam' or not path.is_file(): raise ValueError('Select mfsim.nam')
    sim=flopy.mf6.MFSimulation.load(sim_ws=str(path.parent),verbosity_level=0,strict=True,lazy_io=True)
    models=[sim.get_model(n) for n in sim.model_names if sim.get_model(n).model_type.lower().startswith('gwf')]
    if len(models)!=1: raise ValueError('Expected exactly one GWF model')
    mg=models[0].modelgrid
    if mg.grid_type not in ('structured','vertex'): raise ValueError('Only DIS and DISV grid overlays supported')
    return mg


def transform_xy(xyz,grid,coordinates):
    a=np.asarray(xyz,float).copy()
    if grid is not None and coordinates=='local': a[...,0],a[...,1]=grid.get_coords(a[...,0],a[...,1])
    return a


def figure(data,levels,unit,*,grid=None,coordinates='local',three=False):
    from matplotlib.figure import Figure
    from matplotlib.collections import LineCollection
    from matplotlib import colormaps
    fig=Figure(figsize=(10,6),layout='constrained'); ax=fig.add_subplot(111,projection='3d' if three else None)
    if grid is not None and not three:
        edges=grid.grid_lines
        # DISV grid_lines may be a per-layer dict in some FloPy versions.
        if isinstance(edges,dict): edges=next(iter(edges.values()))
        ax.add_collection(LineCollection(edges,colors='#b5bec8',linewidths=.5))
        if data['well_node'] is not None:
            from matplotlib.collections import PolyCollection
            ncpl=int(np.prod(grid.shape[1:]))
            def vertices(node):
                index=(node-1)%ncpl
                if grid.grid_type=='structured': return grid.get_cell_vertices(index//grid.ncol,index%grid.ncol)
                return grid.get_cell_vertices(index)
            if data['well_node']>int(np.prod(grid.shape)) or any(c['node']>int(np.prod(grid.shape)) for c in capture_cells(data)): raise ValueError('Selected node outside overlay grid')
            polygons=[vertices(c['node']) for c in capture_cells(data)]
            if polygons: ax.add_collection(PolyCollection(polygons,facecolors='#6d9fc8',alpha=.25,edgecolors='none',label='Sampled cells (all layers projected)'))
            ax.add_collection(PolyCollection([vertices(data['well_node'])],facecolors='none',edgecolors='#a52323',linewidths=2,label='Selected well cell'))
    groups=sorted({k[0] for k in data['keys']}); colors={g:colormaps['tab10'](i%10) for i,g in enumerate(groups)}
    labels=set()
    for key,pts in data['tracks'].items():
        _,xyz=elapsed(pts,data['ends'].get(key)); a=transform_xy(xyz,grid,coordinates); label=f'Group {key[0]}' if key[0] not in labels else None; labels.add(key[0]); ax.plot(*a.T[:3 if three else 2],color=colors[key[0]],lw=1.3,label=label)
    for key,e in data['ends'].items():
        if data['well_node'] is not None:
            p=e.start if data['direction']=='forward' else e.end
        else: p=e.end
        a=transform_xy([[p.x,p.y,p.z]],grid,coordinates)[0]; ax.scatter(*a[:3 if three else 2],marker='o',facecolors='none',edgecolors=[colors[key[0]]],s=32)
    all_markers=markers(data,levels)
    for i,level in enumerate(levels):
        rows=[r for r in all_markers if r['elapsed']==level]; a=transform_xy([[r['x'],r['y'],r['z']] for r in rows],grid,coordinates) if rows else np.empty((0,3))
        if len(a): ax.scatter(*a.T[:3 if three else 2],marker='x',s=30,label=f'{level:g} {unit}',color=colormaps['plasma']((i+1)/(len(levels)+1)))
    ax.set_xlabel('X'); ax.set_ylabel('Y'); ax.set_title('MODPATH 7 | '+('well-cell selection' if data['well_node'] is not None else 'particle tracks'))
    if three: ax.set_zlabel('Elevation')
    else: ax.autoscale(); ax.set_aspect('equal',adjustable='datalim')
    if ax.get_legend_handles_labels()[0]: ax.legend(loc='best',fontsize=8)
    return fig


def _csv(path,rows,fields):
    with Path(path).open('w',newline='',encoding='utf-8') as f:
        w=csv.DictWriter(f,fieldnames=fields); w.writeheader(); w.writerows(rows)


def export(data,levels,unit,out,*,grid=None,coordinates='local'):
    from matplotlib.backends.backend_agg import FigureCanvasAgg
    out=Path(out); out.mkdir(parents=True,exist_ok=True)
    for name,three in [('map',False),('3d',True)]:
        fig=figure(data,levels,unit,grid=grid,coordinates=coordinates,three=three); FigureCanvasAgg(fig).print_png(str(out/(name+'.png'))); fig.clear()
    points=[asdict(p) for pts in data['tracks'].values() for p in pts]
    _csv(out/'tracks.csv',points,['group','particle','sequence','node','layer','time','x','y','z'])
    ends=[dict(group=k[0],particle=k[1],status=e.status,start_node=e.start.node,end_node=e.end.node,time0=e.start.time,time=e.end.time,duration=e.duration,x0=e.start.x,y0=e.start.y,z0=e.start.z,x=e.end.x,y=e.end.y,z=e.end.z) for k,e in data['ends'].items()]
    _csv(out/'endpoints.csv',ends,['group','particle','status','start_node','end_node','time0','time','duration','x0','y0','z0','x','y','z'])
    _csv(out/'isochrones.csv',markers(data,levels),['group','particle','elapsed','x','y','z'])
    _csv(out/'capture_cells.csv',capture_cells(data),['node','particles','min_time','max_time','mean_time'])
    r=report(data,levels,unit); r['input_coordinates']=coordinates; r['grid_overlay']=None if grid is None else grid.grid_type; r['csv_coordinates']='original file coordinates'; (out/'modpath.json').write_text(json.dumps(r,indent=2,allow_nan=False)+'\n'); return r
