"""Resolve existing adapters and one saved layer, with explicit CRS provenance."""
from contextlib import ExitStack
from pathlib import Path
import json
import math
import re
import numpy as np
from .contours import MapData, structured_polygons


def crs_text(value):
    if value is None: return None
    if hasattr(value,'to_string'): value=value.to_string()
    if isinstance(value,np.ndarray):
        if value.size==0: return None
        if value.size!=1: raise ValueError('Ambiguous CRS value')
        value=value.item()
    # FloPy 3.12 MFList stores CRS as one structured record ('crs', value).
    if isinstance(value,np.void): value=value.item()
    if isinstance(value,(tuple,list)):
        tag=value[0] if value else None
        if isinstance(tag,bytes): tag=tag.decode('utf-8')
        if len(value)==2 and str(tag).strip().lower()=='crs':
            return crs_text(value[1])
        if len(value)==1: return crs_text(value[0])
        raise ValueError('Ambiguous CRS record')
    if isinstance(value,bytes): value=value.decode('utf-8')
    value=str(value).strip().strip('"').strip("'").strip('\x00')
    if not value or value.lower() in ('none','unknown'): return None
    if value.isdigit(): return 'EPSG:'+value
    if re.fullmatch(r'epsg:\s*\d+',value,re.I): return 'EPSG:'+value.split(':')[1].strip()
    return value


def package_crs(package,modelgrid=None):
    for key in ('crs','_crs'):
        item=getattr(package,key,None); getter=getattr(item,'get_data',None)
        if callable(getter):
            val=crs_text(getter())
            if val: return val
    # modelgrid may carry an already parsed pyproj CRS. No implicit reprojection.
    try: return crs_text(getattr(modelgrid,'crs',None))
    except ImportError: return None


def settings(path):
    if not path: return None
    d=json.loads(Path(path).read_text(encoding='utf-8'))
    if not isinstance(d,dict) or set(d)-{'xoff','yoff','angrot','epsg','crs'}:
        raise ValueError('Georeference JSON accepts xoff, yoff, angrot, epsg or crs')
    if not all(k in d for k in ('xoff','yoff','angrot')):
        raise ValueError('Georeference JSON requires xoff, yoff, angrot')
    if 'epsg' in d and 'crs' in d: raise ValueError('Use epsg or crs, not both')
    origin=tuple(float(d[k]) for k in ('xoff','yoff','angrot'))
    if not all(map(math.isfinite,origin)): raise ValueError('Nonfinite georeference')
    return origin,crs_text(d.get('epsg',d.get('crs')))


def _plane(ds, index, layer):
    from pump_viewer.analysis import HeadValidity
    raw=np.ma.asarray(ds.get_layer_heads(index,layer))
    validity=HeadValidity.classify(raw[None],ds.boundaries.ibound[layer:layer+1],hdry=ds.metadata.hdry,hnoflo=ds.metadata.hnoflo,
        screen_extreme_heads=(getattr(ds.metadata, 'quantity', None) or 'head') == 'head')
    return np.ma.array(np.ma.getdata(raw),mask=~validity.valid[0]|np.ma.getmaskarray(raw))


def load_map(project, *, pmwin=False, disv=False, kind='head', layer=1, time=None, baseline=None, baseline_time=None, component=None, georef=None, crs=None):
    from pump_viewer.io.modflow.scenario_compare import saved_index
    if kind not in ('head','drawdown','concentration'): raise ValueError('Unknown quantity')
    if pmwin and disv: raise ValueError('DISV requires MF6')
    if baseline and kind!='drawdown': raise ValueError('Baseline is only for drawdown')
    if baseline_time is not None and not disv: raise ValueError('Structured baseline must contain one explicit saved state')
    if kind=='drawdown' and not baseline: raise ValueError('Drawdown requires an explicit baseline')
    if component and kind!='concentration': raise ValueError('Component is only for concentration')
    if georef and not pmwin: raise ValueError('Georeference JSON is for PMWIN only; MF6 uses its own transform')
    units='m'; crs_source='unspecified'
    with ExitStack() as stack:
        if disv:
            from pump_viewer.io.modflow.disv import Project
            ds=stack.enter_context(Project(project)); g=ds.grid
            if not 1<=layer<=g.shape[0]: raise ValueError('Layer outside grid')
            src=ds.source(kind); time=src.time_axis.by_index(0).totim if time is None else time
            if kind=='concentration':
                if component and component!=ds.component: raise ValueError('Unknown GWT component')
                component=ds.component; units='model units (mass/volume)'
            v=ds.values_layer(kind,time,layer-1,baseline,baseline_time)
            polys,centers,ids=g.polygons,g.centers,tuple({'cell2d':i+1} for i in range(g.shape[1]))
            origin=g.origin; source_crs=crs_text(g.crs); time_unit=ds.unit.value
        else:
            from pump_viewer.io.modflow import load_modflow_project
            from pump_viewer.io.pmwin import PmwinAdapter
            from pump_viewer.io.mt3dms import component_dataset, discover_transport
            ds=PmwinAdapter(project).load() if pmwin else load_modflow_project(project); stack.callback(ds.close)
            if not 1<=layer<=ds.grid.nlay: raise ValueError('Layer outside grid')
            t=ds.transform
            if pmwin:
                config=Path(georef) if georef else Path(project)/'pump_viewer_georef.json'
                if georef or config.is_file():
                    (t.x_origin,t.y_origin,t.rotation_deg),t.crs=settings(config); crs_source='PMWIN georeference JSON'
            origin=(t.x_origin,t.y_origin,t.rotation_deg); source_crs=crs_text(t.crs); time_unit=ds.metadata.time_unit.value
            if kind=='concentration':
                inv=discover_transport(project if pmwin else Path(project).parent,ds.grid.shape) if pmwin or ds.metadata.source_format!='mf6' else getattr(ds.metadata,'gwt_inventory',None)
                matches=[c for c in inv.components if component is None or c.id==component] if inv else []
                if len(matches)!=1: raise ValueError('Select one available concentration component with --component')
                component=matches[0].id; units=matches[0].units
                ds=component_dataset(ds,matches[0]); stack.callback(ds.close)
                time_unit=ds.heads.time_axis.unit.value
            axis=ds.heads.time_axis; time=axis.by_index(0).totim if time is None else time
            index=saved_index(axis,time); v=_plane(ds,index,layer-1)
            if kind=='drawdown':
                from pump_viewer.ui.model import load_baseline
                b=load_baseline(ds,baseline); stack.callback(b.close); v=_plane(b,0,layer-1)-v
            polys,centers,ids=structured_polygons(ds.grid,t)
        if source_crs and crs_text(crs) and source_crs!=crs_text(crs):
            # Never silently reinterpret existing projected coordinates.
            raise ValueError('Explicit CRS differs from model CRS; no implicit reprojection')
        resolved=source_crs or crs_text(crs)
        if source_crs and not pmwin: crs_source='MODFLOW grid transform / package or GRB'
        elif crs and not source_crs: crs_source='explicit CLI assignment'
        # A geographic CRS is incompatible with metre-based grid dimensions.
        if resolved:
            try:
                from pyproj import CRS
            except ImportError:
                if resolved.upper() in ('EPSG:4326','EPSG:4258','OGC:CRS84'): raise ValueError('Geographic CRS cannot describe metre grid coordinates')
            else:
                c=CRS.from_user_input(resolved)
                if not c.is_projected or any(abs(ax.unit_conversion_factor-1)>1e-10 for ax in c.axis_info[:2]):
                    raise ValueError('Grid CRS must be projected with metre axes')
        meta=dict(grid='DISV' if disv else ('PMWIN' if pmwin else 'DIS'),quantity=kind,layer=layer,totim=float(time),time_unit=time_unit,units=units,component=component,origin=list(origin),crs=resolved,crs_source=crs_source,baseline=str(baseline) if baseline else None,baseline_time=baseline_time,interpolation='valid-cell triangular fan; shared vertex = bounded local linear fit of incident valid cell centres; no outside-domain interpolation')
        if kind=='drawdown' and not disv:
            from pump_viewer.ui.model import reference_label, reference_short
            meta['reference']=reference_label(b)
            meta['reference_short']=reference_short(b)
            if b.metadata.source_format in ('first-saved-reference','selected-saved-reference'):
                meta['baseline_time']=float(b.heads.time_axis.by_index(0).totim)
            elif b.metadata.source_format=='explicit-starting-reference':
                meta['baseline_time']=None
        return MapData(polys,np.asarray(centers),v,ids,meta)
