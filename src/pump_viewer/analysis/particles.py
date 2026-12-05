"""Frozen-frame, cell-face streamline tracing in physical model coordinates.

Fluxes are interpolated linearly between opposite faces in fractional cell
coordinates. Integrate each component analytically up to the first face.
Uses saturated thickness only for confirmed convertible layers, otherwise
full geometric thickness. Not MODPATH or transient tracking.
"""
from __future__ import annotations
from dataclasses import dataclass
from collections import Counter
import math
import re
from pathlib import Path
import numpy as np
from .masks import HeadValidity
from .section_features import load_features

Cell = tuple[int, int, int]

@dataclass(frozen=True)
class ParticleSeed:
    cell: Cell

@dataclass(frozen=True)
class ParticlePath:
    seed: ParticleSeed
    direction: str
    points: np.ndarray  # model X,Y,Z, not world or VE
    cells: tuple[Cell, ...]
    status: str
    travel_time: float | None
    # Stage 7: estimated travel time at every stored vertex (same order as points;
    # analytical in-cell time × local n_e), None without porosity.
    point_times: tuple | None = None

STATUS = {'drain':'Drain', 'recharge':'Recharge', 'constant_head':'Constant head', 'edge':'Model boundary',
          'inactive':'Inactive cell', 'dry':'Dry cell', 'invalid':'Missing head / geometry',
          'barrier':'Impermeable barrier', 'stagnant':'No outgoing flow',
          'limit':'Transition limit', 'geometry':'Incompatible vertical face',
          'cycle':'Repeated transition'}


def _exit(a, b, x):
    """Time to reachable boundary for dx/dt = a + b*x, or infinity."""
    v = a+b*x
    if v == 0: return math.inf, 0
    face = 1 if v > 0 else 0
    distance = face-x
    if distance == 0: return 0., face
    target = a+b*face
    if target*v <= 0: return math.inf, face
    if abs(b*distance/v) < 1e-10: return distance/v, face
    return math.log(target/v)/b, face


def _advance(a,b,x,t):
    v=a+b*x
    if v==0: return x
    if b==0: return x+v*t
    # The exponential cannot overflow before a reachable exit on this axis.
    return x+v*math.expm1(b*t)/b


def saturated_layers(dataset):
    # Only L1 is documented unconfined in mm4; do not reuse the H-specific
    # suspicious-head policy for L4 as if it were a physical layer type.
    if dataset.metadata.source_format=='pmwin-mm4' and dataset.grid.nlay==5:
        return (0,)
    text=dataset.metadata.geometry_provenance.get('layer_type','')
    match=re.fullmatch(r'(BCF6?|LPF|UPW)\.(LAYCON|LAYTYP)=\[([\d,\s+-]+)\]',text)
    if not match: return ()
    try: types=[int(x) for x in match[3].split(',')]
    except ValueError: return ()
    if len(types)!=dataset.grid.nlay: return ()
    return tuple(k for k,t in enumerate(types) if (t in (1,3) if match[2]=='LAYCON' else t!=0))


class ParticleTracker:
    def __init__(self, dataset, heads, flows, *, drains=(), recharge=None, barriers=(), porosity=None, max_cells=600):
        self.dataset=dataset; self.g=dataset.grid; g=self.g
        if porosity is not None:
            porosity = np.asarray(porosity, dtype=float)
            if porosity.ndim not in (0, 3) or (porosity.ndim == 3 and porosity.shape != g.shape):
                raise ValueError('Porosity field shape must match the model')
            if not np.all(np.isfinite(porosity) & (porosity > 0) & (porosity <= 1)):
                raise ValueError('Porosity must be in (0, 1]')
            if porosity.ndim == 0:
                porosity = float(porosity)
        if not 1 <= max_cells <= 2000: raise ValueError('Transition limit: 1–2000')
        self.porosity=porosity; self.max_cells=max_cells
        self.flows=tuple(np.asarray(f) for f in flows)
        if len(self.flows)!=3 or any(f.shape!=g.shape or not np.isfinite(f).all() for f in self.flows):
            raise ValueError('Invalid face-flow field')
        md=dataset.metadata
        self.mask=HeadValidity.classify(heads,dataset.boundaries.ibound,hdry=md.hdry,hnoflo=md.hnoflo)
        self.valid=self.mask.valid.copy()
        self.tops=np.stack([g.layer_top(k) for k in range(g.nlay)])
        self.saturated_layers=saturated_layers(dataset)
        raw=np.asarray(np.ma.getdata(heads))
        self.unsaturated=np.zeros(g.shape,dtype=bool)
        for k in self.saturated_layers:
            self.tops[k]=np.minimum(self.tops[k],raw[k])
            self.unsaturated[k]=self.valid[k] & (self.tops[k]<=g.botm[k])
        self.valid &= ~self.unsaturated & (self.tops>g.botm)
        self.drains=set(drains)
        # Positive RCH is a top-boundary inflow in the uppermost layer.
        # CBC has no exterior face array, so use the RCH cell rate as that
        # cell's upper-face flux and terminate reverse paths there.
        self.recharge={tuple(c):float(q) for c,q in (recharge or {}).items()
                       if math.isfinite(float(q)) and float(q)>0}
        self.barriers={frozenset(b) for b in barriers}
        self.x=np.r_[0.,np.cumsum(g.delr)]; self.y=np.r_[0.,np.cumsum(g.delc)]

    def inside(self,c): return all(0<=v<n for v,n in zip(c,self.g.shape))

    def bounds(self,c):
        k,i,j=c; g=self.g
        top=float(self.tops[c]); bottom=float(g.botm[c])
        return top,bottom

    def xyz(self,c,f):
        k,i,j=c; z0,z1=self.bounds(c); z,y,x=f
        xx=self.x[j]+x*self.g.delr[j]; yy=self.y[i]+y*self.g.delc[i]
        tr=self.dataset.transform
        return (xx if tr.col_zero_west else self.x[-1]-xx,
                self.y[-1]-yy if tr.row_zero_north else yy,z0+(z1-z0)*z)

    def invalid(self,c):
        if not self.inside(c): return 'edge'
        if self.mask.inactive[c]: return 'inactive'
        if self.mask.dry[c] or self.unsaturated[c]: return 'dry'
        if not self.valid[c] or self.bounds(c)[0]<=self.bounds(c)[1]: return 'invalid'
        return None

    def velocities(self,c,sign):
        k,i,j=c; top,bottom=self.bounds(c)
        volume=(top-bottom)*self.g.delr[j]*self.g.delc[i]
        a=[]; b=[]
        for axis,flow in enumerate(reversed(self.flows)):
            previous=list(c); previous[axis]-=1
            left=float(flow[tuple(previous)]) if previous[axis]>=0 else 0.
            if axis==0 and k==0:
                left=self.recharge.get(c,0.)
            right=float(flow[c])
            a.append(sign*left/volume); b.append(sign*(right-left)/volume)
        return a,b

    def trace(self,seed,direction='backward'):
        if direction not in ('forward','backward'): raise ValueError('Unknown direction')
        c=seed.cell
        if not self.inside(c): raise ValueError('Seed outside grid')
        f=[.5,.5,.5]; cells=[c]; elapsed=0.; seen=set(); vtimes=[0.]
        # Invalid seeds remain auditable at the original geometric cell center,
        # not at the HDRY sentinel or below the model.
        if self.invalid(c):
            k,i,j=c; x,y=self.xyz(c,f)[:2]
            points=[(x,y,float((self.g.layer_top(k)[i,j]+self.g.botm[c])/2))]
        else: points=[self.xyz(c,f)]
        sign=1 if direction=='forward' else -1
        status=self.invalid(c)
        if status is None:
            for step in range(self.max_cells):
                if direction=='forward' and c in self.drains: status='drain'; break
                if step and self.dataset.boundaries.ibound[c]<0: status='constant_head'; break
                a,b=self.velocities(c,sign)
                exits=[_exit(a[d],b[d],f[d]) for d in range(3)]
                axis=min(range(3),key=lambda d:exits[d][0]); t,face=exits[axis]
                if not math.isfinite(t): status='stagnant'; break
                if t<0: status='invalid'; break
                n_cell=(self.porosity[c] if isinstance(self.porosity, np.ndarray) else self.porosity) if self.porosity is not None else None
                for frac in (.333333333333,.666666666667,1.):
                    pos=[min(1.,max(0.,_advance(a[d],b[d],f[d],t*frac))) for d in range(3)]
                    if frac==1.: pos[axis]=float(face)
                    points.append(self.xyz(c,pos))
                    if n_cell is not None: vtimes.append(elapsed + t*frac*n_cell)
                if self.porosity is not None:
                    elapsed += t * (self.porosity[c] if isinstance(self.porosity, np.ndarray) else self.porosity)
                next_cell=list(c); next_cell[axis]+=1 if face else -1; nxt=tuple(next_cell)
                # Recharge enters the upper face of an uppermost-layer cell.
                # The boundary is represented by the package term, not by a
                # CBC face array, so stop a reverse path at that source.
                if axis==0 and face==0 and c in self.recharge:
                    status='recharge'; break
                if frozenset((c,nxt)) in self.barriers: status='barrier'; break
                status=self.invalid(nxt)
                if status: break
                # MODPATH-style local coordinates: horizontal transitions
                # retain the particle's fractional elevation within the layer.
                # Adjacent cells in a stepped layer need not overlap in absolute Z.
                f=pos.copy(); f[axis]=float(1-face)
                if axis==0:
                    # Vertical neighbours share a layer interface; retain the
                    # face coordinate and reject only a genuinely inconsistent
                    # vertical connection.
                    top,bottom=self.bounds(nxt); z=points[-1][2]
                    expected=top if face else bottom
                    if abs(z-expected)>1e-8: status='geometry'; break
                transition=(c,nxt,tuple(round(v,7) for v in f))
                if transition in seen: status='cycle'; break
                seen.add(transition); c=nxt; cells.append(c)
            else: status='limit'
        ok=self.porosity is not None and math.isfinite(elapsed) and len(points)>1
        return ParticlePath(seed,direction,np.asarray(points),tuple(cells),status,
                            elapsed if ok else None, tuple(vtimes) if ok and len(vtimes)==len(points) else None)


@dataclass
class ParticleResult:
    paths: tuple[ParticlePath,...]
    metadata: dict
    heads: np.ndarray
    valid: np.ndarray


def _features(dataset):
    # Section and particle overlays share one PMWIN/NAM discovery policy and
    # the same read_drains/read_barriers parsers.
    features=load_features(dataset)
    if features.warnings: raise ValueError('; '.join(features.warnings))
    return features.drains,features.barriers,features.sources


def _path_porosity_sources(path, origin):
    """Source label(s) of the porosity used in the cells a path crossed (Stage 6)."""
    if origin is None:
        return None
    from pump_viewer.io.pmwin.porosity import origin_at
    return list(dict.fromkeys(origin_at(origin, c) for c in path.cells))


def calculate_particles(dataset, project, index, *, layers=None, direction='backward', seed_rule='drains',
                        click=None, porosity=None, heads=None, scenario='pumping', seeds=None,
                        porosity_origin=None, porosity_label=None):
    # Import after budget.reader has finished importing analysis.work.
    from pump_viewer.io.budget import FACE_TERMS
    if project is None or project.cbc is None:
        raise ValueError('No CBC flow data: '+ '; '.join(project.errors if project else []))
    if getattr(project.cbc, 'domain_only', False):
        raise ValueError('MF6 particle tracking is not supported in MVP')
    tp=dataset.heads.time_axis.by_index(index); source=project.cbc
    key=(tp.kstp,tp.kper)
    if key not in source.keys: raise ValueError('No CBC for selected step')
    ix=source.keys.index(key)
    if source.totim(ix) is None or not math.isclose(source.totim(ix),tp.totim,rel_tol=1e-6,abs_tol=1e-7):
        raise ValueError('Head and CBC TOTIM differ')
    terms=source.get_terms(ix)
    if not all(n in terms for n in FACE_TERMS): raise ValueError('Incomplete three-face flow field')
    flows=source.face_flows(ix)
    q=source.read_term(ix,'DRAINS') if 'DRAINS' in terms else None
    sinks={tuple(map(int,c)) for c in np.argwhere(q<0)} if q is not None else set()
    recharge_values=source.read_term(ix,'RECHARGE') if 'RECHARGE' in terms else None
    recharge=({tuple(map(int,c)):float(recharge_values[tuple(c)])
               for c in np.argwhere(recharge_values>0)} if recharge_values is not None else {})
    drn,hfb,files=_features(dataset)
    package_cells={ (d.k,d.i,d.j) for d in drn[tp.kper]} if tp.kper<len(drn) else set()
    barriers=[((b.k,*b.first),(b.k,*b.second)) for b in hfb if b.hydraulic_characteristic==0]
    heads=dataset.get_heads(index) if heads is None else heads
    tracker=ParticleTracker(dataset,heads,flows,drains=sinks,recharge=recharge,barriers=barriers,porosity=porosity)
    g=dataset.grid; layers=tuple(range(g.nlay)) if layers is None else tuple(layers)
    if not layers or any(not 0<=k<g.nlay for k in layers): raise ValueError('Layer outside grid')
    if seeds is not None: cells=[s.cell for s in seeds if s.cell[0] in layers]
    elif seed_rule=='drains': cells=sorted(c for c in (package_cells or sinks) if c[0] in layers)
    elif seed_rule=='grid':
        stride=max(1,math.ceil(math.sqrt(g.nrow*g.ncol*len(layers)/200)))
        cells=[(k,i,j) for k in layers for i in range(stride//2,g.nrow,stride) for j in range(stride//2,g.ncol,stride) if tracker.valid[k,i,j]]
    elif seed_rule=='click': cells=[click] if click is not None and click[0] in layers else []
    else: raise ValueError('Unknown seed source')
    if not cells: raise ValueError('No seeds for selected rule and layers')
    if len(cells)>500: raise ValueError('Too many seeds (>500); select a layer or regular grid')
    if direction not in ('both','forward','backward'): raise ValueError('Unknown direction')
    directions=('forward','backward') if direction=='both' else (direction,)
    paths=tuple(tracker.trace(ParticleSeed(c),d) for c in cells for d in directions)
    metadata=dict(view='particles', scenario=scenario, totim=tp.totim, kstp=tp.kstp+1,kper=tp.kper+1,
        time_unit=dataset.metadata.time_unit.value, tracking='instantaneous', direction=direction,
        seed_rule=seed_rule, seed_count=len(cells), seed_cells=[[v+1 for v in c] for c in cells],
        layers=[k+1 for k in layers], source=str(source.path), source_files=list(dataset.metadata.source_files)+list(files)+[str(source.path)],
        barrier_count=len(barriers), hfb_count=len(hfb), barriers_checked=True, recharge_cell_count=len(recharge), porosity=('spatial' if isinstance(tracker.porosity, np.ndarray) else tracker.porosity),
        porosity_range=([float(np.min(tracker.porosity[dataset.boundaries.ibound != 0])), float(np.max(tracker.porosity[dataset.boundaries.ibound != 0]))] if isinstance(tracker.porosity, np.ndarray) and np.any(dataset.boundaries.ibound != 0) else None),
        seed_origin=('DRN package' if package_cells else 'negative CBC DRAINS') if seed_rule=='drains' and seeds is None else seed_rule,
        travel_time_note='Estimated time along traced portion using adopted thickness and porosity; not time to destination for incomplete paths' if porosity is not None else None,
        status_counts=dict(Counter(p.status for p in paths)), path_count=len(paths),
        path_details=[dict(seed_cell=[v+1 for v in p.seed.cell],direction=p.direction,status=p.status,
                           last_entered_cell=[v+1 for v in p.cells[-1]],endpoint_model=p.points[-1].tolist(),
                           vertices=len(p.points),travel_time=p.travel_time,
                           porosity_sources=_path_porosity_sources(p, porosity_origin)) for p in paths],
        porosity_label=porosity_label,
        travel_time_estimates=[p.travel_time for p in paths] if porosity is not None else None,
        method='linear face flux / cell water-volume approximation; analytical cell exit', max_cells=tracker.max_cells,
        saturated_thickness_layers=[k+1 for k in tracker.saturated_layers],
        thickness_note='Confirmed convertible layers: min(head, top)-bottom; other layers: geometric thickness')
    return ParticleResult(paths,metadata,heads,tracker.valid)


def load_natural(pump, path):
    """Explicit independent natural project with its own heads and CBC."""
    from pump_viewer.io.budget import BudgetProject
    from pump_viewer.io.pmwin import PmwinAdapter
    from pump_viewer.io.modflow import load_modflow_project
    path=Path(path)
    natural=PmwinAdapter(path).load() if (path/'discret.dat').is_file() else load_modflow_project(path)
    try:
        a,b=pump.grid,natural.grid
        if a.shape!=b.shape or any(not np.array_equal(getattr(a,n),getattr(b,n)) for n in ('delr','delc','top','botm')):
            raise ValueError('Natural scenario geometry differs')
        if any(getattr(pump.transform,n)!=getattr(natural.transform,n) for n in ('x_origin','y_origin','rotation_deg','row_zero_north','col_zero_west','crs')) or pump.metadata.time_unit!=natural.metadata.time_unit or pump.metadata.length_unit!=natural.metadata.length_unit:
            raise ValueError('Natural scenario coordinates or units differ')
        project=BudgetProject.from_dataset(natural)
        if not project.cbc: raise ValueError('No natural scenario CBC')
        return natural,project
    except BaseException:
        natural.close(); raise


def natural_index(natural,totim):
    # Single saved state is user-declared steady natural scenario.
    axis=natural.heads.time_axis
    if len(axis)==1: return 0
    indices=[i for i,p in enumerate(axis.points) if math.isclose(p.totim,totim,rel_tol=1e-7,abs_tol=1e-7)]
    if len(indices)!=1: raise ValueError('No unique natural scenario frame for TOTIM')
    return indices[0]


def calculate_scenarios(pump,project,index,*,natural=None,scenario='pumping',heads=None,**options):
    results=[]
    if scenario in ('pumping','both'):
        results.append(calculate_particles(pump,project,index,heads=heads,**options))
    if scenario in ('natural','both'):
        if natural is None: raise ValueError('No explicit natural scenario project with CBC')
        model,budget=natural
        if project and project.cbc and budget.cbc and project.cbc.path.resolve()==budget.cbc.path.resolve():
            raise ValueError('One CBC cannot represent two independent scenarios')
        requested=pump.heads.time_axis.by_index(index)
        i=natural_index(model,requested.totim)
        natural_options=dict(options)
        if options.get('seed_rule','drains')=='drains':
            if results:
                natural_options['seeds']=tuple(ParticleSeed(tuple(v-1 for v in c)) for c in results[0].metadata['seed_cells'])
            else:
                drn,_,_= _features(pump)
                cells={(d.k,d.i,d.j) for d in drn[requested.kper]} if requested.kper<len(drn) else set()
                if not cells and project and project.cbc and (requested.kstp,requested.kper) in project.cbc.keys:
                    ix=project.cbc.keys.index((requested.kstp,requested.kper))
                    if 'DRAINS' in project.cbc.get_terms(ix):
                        cells={tuple(map(int,c)) for c in np.argwhere(project.cbc.read_term(ix,'DRAINS')<0)}
                if not cells: raise ValueError('No pumping-project drain cells; select grid or click seeds')
                natural_options['seeds']=tuple(ParticleSeed(c) for c in sorted(cells))
        result=calculate_particles(model,budget,i,scenario='natural',**natural_options)
        result.metadata['comparison_requested_totim']=requested.totim
        result.metadata['comparison_time_policy']='single explicitly supplied natural state' if len(model.heads.time_axis)==1 else 'exact TOTIM'
        if options.get('seed_rule','drains')=='drains': result.metadata['seed_origin']='pumping project'
        results.append(result)
    if not results: raise ValueError('Unknown particle scenario')
    return tuple(results)
