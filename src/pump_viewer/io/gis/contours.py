"""Cell-centred contour reconstruction on structured and convex polygon grids.

Interpolate only inside valid cells: bounded local linear fits at shared vertices,
then piecewise linear interpolation over centre/edge triangles. Not a solver or
kriging. Outer vertices inherit adjacent values; no extrapolation outside cells.
Contours are approximate between cell centres.
"""
from dataclasses import dataclass
import math
import numpy as np
from pump_viewer.analysis.work import checkpoint


@dataclass
class MapData:
    polygons: tuple
    centers: np.ndarray
    values: np.ma.MaskedArray
    ids: tuple
    metadata: dict

    def __post_init__(self):
        self.values = np.ma.masked_invalid(np.ma.asarray(self.values, dtype=float).reshape(-1))
        if len(self.polygons) != self.values.size or len(self.centers) != self.values.size or len(self.ids) != self.values.size:
            raise ValueError('Grid and result sizes differ')
        if not self.values.count():
            raise ValueError('Selected layer has no valid values')


def transform_xy(xy, xoff, yoff, angrot):
    a = np.asarray(xy, dtype=float)
    t = math.radians(angrot)
    return a @ np.array([[math.cos(t), math.sin(t)], [-math.sin(t), math.cos(t)]]) + [xoff, yoff]


def structured_polygons(grid, transform):
    x = np.r_[0., np.cumsum(grid.delr)]
    y = np.r_[0., np.cumsum(grid.delc)]
    if not transform.col_zero_west:
        x = x[-1] - x
    if transform.row_zero_north:
        y = y[-1] - y
    origin = (transform.x_origin, transform.y_origin, transform.rotation_deg)
    polys, centers, ids = [], [], []
    for i in range(grid.nrow):
        checkpoint()
        for j in range(grid.ncol):
            xl, xr = sorted(x[j:j+2]); yl, yr = sorted(y[i:i+2])
            p = transform_xy([[xl, yl], [xr, yl], [xr, yr], [xl, yr]], *origin)
            polys.append(p); centers.append(p.mean(axis=0)); ids.append({'row': i+1, 'column': j+1})
    return tuple(polys), np.asarray(centers), tuple(ids)


def levels_for(values, step=None, levels=None):
    v = np.ma.asarray(values).compressed()
    if not len(v) or not np.isfinite(v).all():
        raise ValueError('No finite contour values')
    lo, hi = float(v.min()), float(v.max())
    if step is not None and levels is not None:
        raise ValueError('Choose a contour step or explicit levels')
    if levels is not None:
        lev = np.asarray(levels, dtype=float)
        if lev.ndim != 1 or not len(lev) or len(lev) > 200 or not np.isfinite(lev).all() or np.any(np.diff(lev)<=0):
            raise ValueError('Specify 1–200 strictly increasing finite levels')
        return lev[(lev>lo)&(lev<hi)]
    if step is not None and (not math.isfinite(step) or step<=0):
        raise ValueError('Contour step must be positive and finite')
    if lo==hi: return np.empty(0)
    if step is None:
        from matplotlib.ticker import MaxNLocator
        lev = MaxNLocator(nbins=8).tick_values(lo,hi)
    else:
        if not math.isfinite((hi-lo)/step) or (hi-lo)/step>201:
            raise ValueError('Contour step would generate more than 200 levels')
        start = math.ceil(lo/step)
        end = math.floor(hi/step)
        lev = (np.arange(max(0,end-start+1),dtype=float)+start)*step
    return lev[(lev>lo)&(lev<hi)]


def triangulation(data):
    """Use shared vertices and valid-cell triangle fans; never bridge holes."""
    from matplotlib.tri import Triangulation
    # Translate first, to reduce cancellation for large projected coordinates.
    offset = np.asarray(data.centers[0], float)
    # Exact shared mesh coordinates are expected from MODFLOW and generated DIS.
    vertices, totals, counts, lookup, faces, incident = [], [], [], {}, [], {}
    valid = ~np.ma.getmaskarray(data.values)
    for i in np.flatnonzero(valid):
        if i%1024==0: checkpoint('Reconstructing contour mesh…')
        ring=[]; value=float(data.values[i]); p=np.asarray(data.polygons[i],float)-offset
        if len(p)<3: raise ValueError('Invalid polygon')
        if not np.isfinite(p).all(): raise ValueError('Invalid polygon coordinates')
        for xy in p:
            key=tuple(xy)
            j=lookup.get(key)
            if j is None:
                j=len(vertices); lookup[key]=j; vertices.append(xy); totals.append(0.); counts.append(0)
            totals[j]+=value; counts[j]+=1; ring.append(j)
            incident.setdefault(j,[]).append(int(i))
        center_xy=np.asarray(data.centers[i])-offset
        edge=np.roll(p,-1,axis=0)-p; delta=center_xy-p
        cross_values=edge[:,0]*delta[:,1]-edge[:,1]*delta[:,0]
        tol=1e-10*max(1.,float(np.max(np.linalg.norm(edge,axis=1)))**2)
        if np.any(cross_values>tol) and np.any(cross_values< -tol): raise ValueError('Cell center lies outside its convex polygon')
        center=len(vertices); vertices.append(center_xy); totals.append(value); counts.append(1)
        for j,k in zip(ring,ring[1:]+ring[:1]):
            a,b=np.asarray(vertices[j])-vertices[center],np.asarray(vertices[k])-vertices[center]
            cross=a[0]*b[1]-a[1]*b[0]
            if cross==0: continue
            faces.append((center,j,k) if cross>0 else (center,k,j))
    if not faces: raise ValueError('No nondegenerate valid cells')
    xy=np.asarray(vertices); z=np.asarray(totals)/counts
    for j,cells in incident.items():
        if j%1024==0: checkpoint()
        if len(cells)==1: continue
        coords=np.asarray(data.centers[cells])-offset
        vals=np.asarray(data.values[cells],float)
        center=coords.mean(axis=0); mean=vals.mean()
        v=coords-center
        if len(cells)==2:
            axis=coords[1]-coords[0]; norm=float(axis@axis)
            if norm==0: raise ValueError('Duplicate cell centres')
            value=vals[0]+float((xy[j]-coords[0])@axis)/norm*(vals[1]-vals[0])
        else:
            # Minimum-norm local affine fit; clip to the neighbouring range to
            # avoid introducing artificial extrema on irregular grids.
            scale=max(float(np.max(np.abs(v))),1e-12)
            grad=np.linalg.lstsq(v/scale,vals-mean,rcond=1e-10)[0]/scale
            value=mean+float((xy[j]-center)@grad)
        z[j]=np.clip(value,vals.min(),vals.max())
    return Triangulation(xy[:,0],xy[:,1],np.asarray(faces)),z,offset


def line_features(data, *, step=None, levels=None):
    from matplotlib.figure import Figure
    lev=levels_for(data.values,step,levels)
    if not len(lev): return [],[]
    mesh,z,offset=triangulation(data)
    fig=Figure(); ax=fig.add_subplot()
    contour=ax.tricontour(mesh,z,levels=lev)
    features=[]
    for level,segments in zip(contour.levels,contour.allsegs):
        for seg in segments:
            xy=np.asarray(seg)+offset
            if len(xy)<2 or not np.isfinite(xy).all() or np.all(xy==xy[0]): continue
            features.append(feature('LineString',xy.tolist(),{'level':float(level),'layer':data.metadata['layer'],'quantity':data.metadata['quantity'],'totim':data.metadata['totim'],'units':data.metadata['units']}))
    fig.clear()
    return features,lev.tolist()


def feature(kind,coordinates,properties):
    return dict(type='Feature',geometry=dict(type=kind,coordinates=coordinates),properties=properties)


def grid_features(data):
    mask=np.ma.getmaskarray(data.values)
    for i,p in enumerate(data.polygons):
        if i%1024==0: checkpoint()
        p=np.asarray(p); ring=np.vstack([p,p[0]]).tolist()
        yield feature('Polygon',[ring],dict(data.ids[i],layer=data.metadata['layer'],value=None if mask[i] else float(data.values[i]),valid=not bool(mask[i]),quantity=data.metadata['quantity'],totim=data.metadata['totim']))


def figure(data, lines, overlays=(), labels=True):
    from matplotlib.figure import Figure
    from matplotlib.collections import PolyCollection,LineCollection
    from matplotlib import colormaps
    fig=Figure(figsize=(10,7),layout='constrained'); ax=fig.add_subplot()
    cmap=colormaps['viridis'].copy(); cmap.set_bad('#bcbcbc')
    collection=PolyCollection(data.polygons,array=data.values,cmap=cmap,edgecolors='none')
    ax.add_collection(collection); ax.autoscale_view()
    extent=ax.get_xlim(),ax.get_ylim()
    if lines:
        segs=[f['geometry']['coordinates'] for f in lines]
        ax.add_collection(LineCollection(segs,colors='#ffffff',linewidths=1.1,zorder=3))
        if labels:
            for i,f in enumerate(lines):
                if i>=300: break
                xy=np.asarray(segs[i]); lengths=np.linalg.norm(np.diff(xy,axis=0),axis=1); cumulative=np.r_[0,np.cumsum(lengths)]
                if cumulative[-1]<=0: continue
                at=cumulative[-1]/2; j=min(np.searchsorted(cumulative,at,side='right')-1,len(lengths)-1)
                if not lengths[j]: continue
                pos=xy[j]+(xy[j+1]-xy[j])*(at-cumulative[j])/lengths[j]
                ax.text(*pos,f"{f['properties']['level']:.6g}",fontsize=8,color='#17212b',ha='center',va='center',bbox=dict(facecolor='white',edgecolor='none',alpha=.8,pad=.5),clip_on=True,zorder=4)
    from .formats import plot_geometry
    for f in overlays: plot_geometry(ax,f['geometry'])
    ax.set_xlim(*extent[0]); ax.set_ylim(*extent[1]); ax.set_aspect('equal')
    m=data.metadata
    title=f"{m['quantity'].capitalize()} | layer {m['layer']} | TOTIM {m['totim']:g}"
    if m.get('reference'): title+='\n'+m['reference']
    ax.set_title(title)
    ax.set_xlabel('X (model/world metres)'); ax.set_ylabel('Y (model/world metres)')
    fig.colorbar(collection,ax=ax,label=(f'Δh vs {m["reference_short"]}, {m["units"]}' if m.get('reference_short') else m['units']))
    return fig
