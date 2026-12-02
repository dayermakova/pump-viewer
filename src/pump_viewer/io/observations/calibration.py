"""Unweighted head calibration on saved times; residual = calculated - observed."""
from dataclasses import dataclass
from pathlib import Path
import csv
import json
import math
import numpy as np
from pump_viewer.io.modflow.scenario_compare import field, saved_index


@dataclass(frozen=True)
class Observation:
    id: str
    layer: int
    row: int
    column: int
    totim: float
    observed: float


def read_csv(path):
    with open(path, newline='', encoding='utf-8-sig') as f:
        reader = csv.DictReader(f)
        required = {'id','layer','row','column','totim','observed'}
        if not required.issubset(reader.fieldnames or []):
            raise ValueError('CSV requires id,layer,row,column,totim,observed')
        out = [Observation(r['id'].strip(), int(r['layer']), int(r['row']), int(r['column']),
                           float(r['totim']), float(r['observed'])) for r in reader]
    return out


def read_obs(path):
    """Native MF6 continuous OBS CSV is simulated, never measured data."""
    with open(path, newline='', encoding='utf-8-sig') as f:
        reader = csv.reader(f)
        header = [x.strip().casefold() for x in next(reader, [])]
        if not header or header[0] != 'time' or len(set(header)) != len(header):
            raise ValueError('MF6 OBS requires unique columns beginning with time')
        rows = {}
        for row in reader:
            if len(row) != len(header):
                raise ValueError('Malformed MF6 OBS row')
            time = float(row[0])
            if not math.isfinite(time) or time in rows:
                raise ValueError('Invalid or duplicate OBS time')
            rows[time] = dict(zip(header[1:], map(float,row[1:])))
    return rows


def metrics(rows):
    valid = [r for r in rows if r['status']=='ok']
    if not valid:
        return dict(n=0, me=None, mae=None, rmse=None, nrmse=None, observed_range=None)
    o = np.array([r['observed'] for r in valid]); e = np.array([r['residual'] for r in valid])
    span = float(np.ptp(o)); rmse = float(np.sqrt(np.mean(e**2)))
    return dict(n=len(valid), me=float(e.mean()), mae=float(np.abs(e).mean()), rmse=rmse,
                nrmse=100*rmse/span if span else None, observed_range=span)


@dataclass
class Calibration:
    rows: list
    metadata: dict
    delr: np.ndarray
    delc: np.ndarray


def evaluate(ds, observations, obs_output=None):
    if not observations:
        raise ValueError('No measurements in CSV')
    rows=[]; seen=set(); sites={}; grouped={}
    for o in observations:
        cell=(o.layer-1,o.row-1,o.column-1)
        if not o.id or not math.isfinite(o.totim) or not math.isfinite(o.observed) or abs(o.observed)>=1e29:
            raise ValueError('Invalid observation id, time or measured head')
        key=(o.id.casefold(),o.totim)
        if key in seen: raise ValueError('Duplicate observation id/time')
        seen.add(key)
        if sites.setdefault(key[0],cell)!=cell: raise ValueError('Observation id changes cell')
        if not all(0<=i<n for i,n in zip(cell,ds.grid.shape)):
            raise ValueError(f'Observation {o.id} outside grid')
        r=dict(id=o.id,layer=o.layer,row=o.row,column=o.column,totim=o.totim,observed=o.observed,
               calculated=None,residual=None,status='unsaved_time')
        rows.append(r)
        try: idx=saved_index(ds.heads.time_axis,o.totim)
        except ValueError: continue
        grouped.setdefault(idx,[]).append((cell,r))
    for idx, items in grouped.items():
        frame=field(ds,idx)
        for cell,r in items:
            if np.ma.is_masked(frame[cell]): r['status']='invalid_cell'; continue
            calculated=float(frame[cell])
            if obs_output is not None:
                matches=[v for t,v in obs_output.items() if math.isclose(t,r['totim'],rel_tol=1e-9,abs_tol=1e-9)]
                if len(matches)!=1 or r['id'].casefold() not in matches[0]:
                    r['status']='missing_obs_output'; continue
                v=matches[0][r['id'].casefold()]
                if not math.isfinite(v) or abs(v)>=1e29: r['status']='invalid_obs_output'; continue
                if not math.isclose(v,calculated,rel_tol=1e-6,abs_tol=1e-5):
                    raise ValueError(f"OBS output does not match saved HEAD at {r['id']} / {r['totim']}")
                calculated=v
            r.update(calculated=calculated,residual=calculated-r['observed'],status='ok')
    meta=dict(statistics=metrics(rows),total=len(rows),excluded=sum(r['status']!='ok' for r in rows),
              residual_convention='calculated - observed',nrmse_definition='100 * RMSE / range of paired observed heads',
              head_unit='m',time_unit=ds.metadata.time_unit.value,source='MF6 OBS verified against HEAD' if obs_output is not None else 'saved HEAD',
              origin=[ds.transform.x_origin,ds.transform.y_origin],rotation_deg=ds.transform.rotation_deg,
              coordinate_system='local metres, row 1 north; no reprojection')
    return Calibration(rows,meta,ds.grid.delr.copy(),ds.grid.delc.copy())


def calibrate(project, measurements, *, pmwin=False, obs=None):
    if pmwin:
        if obs: raise ValueError('MF6 OBS is only supported for MF6')
        from pump_viewer.io.pmwin.adapter import PmwinAdapter
        ds=PmwinAdapter(project).load()
    else:
        from pump_viewer.io.modflow.mf6_adapter import MF6Adapter
        ds=MF6Adapter(project).load()
    try: return evaluate(ds,read_csv(measurements),read_obs(obs) if obs else None)
    finally: ds.close()


def render(result, kind, target, *, time=None, layer=1, site=None):
    from matplotlib.figure import Figure
    from matplotlib.backends.backend_agg import FigureCanvasAgg
    fig=Figure(figsize=(9,6),layout='constrained'); canvas=FigureCanvasAgg(fig); ax=fig.add_subplot()
    rows=[r for r in result.rows if r['status']=='ok']
    if kind=='scatter':
        if not rows: raise ValueError('No valid pairs')
        x=[r['observed'] for r in rows]; y=[r['calculated'] for r in rows]
        lo,hi=min(x+y),max(x+y); pad=max((hi-lo)*.05,.001); lo-=pad; hi+=pad
        ax.scatter(x,y); ax.plot([lo,hi],[lo,hi],'k--',label='1:1'); ax.set(xlim=(lo,hi),ylim=(lo,hi),xlabel='Observed head (m)',ylabel='Calculated head (m)',title='Calibration: observed vs calculated'); ax.set_aspect('equal'); ax.legend()
    elif kind=='map':
        if not 1<=layer or (time is not None and not math.isfinite(time)): raise ValueError('Invalid map selection')
        rows=[r for r in rows if r['layer']==layer and (time is None or math.isclose(r['totim'],time,rel_tol=1e-9,abs_tol=1e-9))]
        if not rows: raise ValueError('No valid pairs at selected layer/time')
        if len({r['totim'] for r in rows})!=1: raise ValueError('Select a single saved TOTIM for map')
        xe=np.r_[0,np.cumsum(result.delr)]; ye=np.r_[0,np.cumsum(result.delc)]
        x=[(xe[r['column']-1]+xe[r['column']])/2 for r in rows]; y=[ye[-1]-(ye[r['row']-1]+ye[r['row']])/2 for r in rows]
        e=[r['residual'] for r in rows]; lim=max(map(abs,e)) or 1.
        for v in xe: ax.axvline(v,color='#ddd',lw=.4)
        for v in ye[-1]-ye: ax.axhline(v,color='#ddd',lw=.4)
        sc=ax.scatter(x,y,c=e,cmap='RdBu_r',vmin=-lim,vmax=lim,s=75,edgecolors='black'); fig.colorbar(sc,ax=ax,label='Calculated − observed (m)')
        ax.set(xlim=(0,xe[-1]),ylim=(0,ye[-1]),xlabel='Local X (m)',ylabel='Local Y (m)',title=f"Residuals | layer {layer} | {rows[0]['totim']:g} {result.metadata['time_unit']}"); ax.set_aspect('equal')
    elif kind=='timeseries':
        sites=sorted({r['id'] for r in rows}); site=site or (sites[0] if sites else None)
        rows=sorted((r for r in result.rows if r['id']==site),key=lambda r:r['totim'])
        if not rows: raise ValueError('Unknown observation site')
        t=[r['totim'] for r in rows]; ax.plot(t,[r['observed'] for r in rows],'o-',label='Observed'); ax.plot(t,[r['calculated'] if r['calculated'] is not None else np.nan for r in rows],'s--',label='Calculated'); ax.legend(); ax.set(xlabel=f"TOTIM ({result.metadata['time_unit']})",ylabel='Head (m)',title=f'Observation {site}')
    else: raise ValueError('Unknown plot')
    canvas.print_png(target)


def export(result, directory, *, time=None, layer=1, site=None):
    directory=Path(directory); directory.mkdir(parents=True,exist_ok=True)
    valid=[r for r in result.rows if r['status']=='ok']
    if time is None:
        times={r['totim'] for r in valid if r['layer']==layer}
        if len(times)==1: time=next(iter(times))
    if site is None and valid: site=sorted({r['id'] for r in valid})[0]
    for kind in ('scatter','map','timeseries'):
        render(result,kind,str(directory/f'{kind}.png'),time=time,layer=layer,site=site)
    with (directory/'pairs.csv').open('w',newline='',encoding='utf-8') as f:
        w=csv.DictWriter(f,fieldnames=list(result.rows[0])); w.writeheader(); w.writerows(result.rows)
    (directory/'calibration.json').write_text(json.dumps({**result.metadata,'map_time':time,'map_layer':layer,'series_site':site},indent=2,allow_nan=False)+'\n',encoding='utf-8')
