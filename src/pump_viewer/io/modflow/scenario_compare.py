"""Strict cellwise comparison of saved structured MF6 scenarios (B minus A)."""
from contextlib import ExitStack
from dataclasses import dataclass
from pathlib import Path
import math
import json
import numpy as np


def compatible(a, b):
    if a.grid.shape != b.grid.shape:
        raise ValueError('Grid dimensions differ')
    for key in ('delr', 'delc', 'top', 'botm'):
        if not np.array_equal(getattr(a.grid, key), getattr(b.grid, key)):
            raise ValueError(f'Grid geometry differs: {key}')
    for key in ('x_origin', 'y_origin', 'rotation_deg', 'crs', 'row_zero_north', 'col_zero_west'):
        if getattr(a.transform, key) != getattr(b.transform, key):
            raise ValueError(f'Grid transform differs: {key}')
    if a.metadata.length_unit != b.metadata.length_unit:
        raise ValueError('Length units differ')
    if a.metadata.time_unit != b.metadata.time_unit:
        raise ValueError('Time units differ; no conversion or interpolation is performed')


def saved_index(axis, time):
    if not math.isfinite(time):
        raise ValueError('TOTIM must be finite')
    found = [i for i, p in enumerate(axis.points) if math.isclose(p.totim, time, rel_tol=1e-9, abs_tol=1e-9)]
    if len(found) != 1:
        raise ValueError(f'TOTIM {time:g} must match exactly one saved state (found {len(found)})')
    return found[0]


def stats(values):
    v = np.asarray(np.ma.asarray(values).compressed(), dtype=float)
    if not len(v):
        return dict(count=0, min=None, max=None, mean=None, rms=None)
    scale = float(np.max(np.abs(v)))
    return dict(count=int(v.size), min=float(v.min()), max=float(v.max()),
                mean=float(v.mean()), rms=scale * float(np.sqrt(np.mean((v/scale)**2))) if scale else 0.)


def field(dataset, index):
    from pump_viewer.qc import field_validity
    raw = dataset.get_heads(index)
    return np.ma.array(np.asarray(np.ma.getdata(raw), dtype=float), mask=~field_validity(dataset, raw).valid | np.ma.getmaskarray(raw))


def difference(a, b, time, kind='head', baseline_a=None, baseline_b=None):
    if kind not in ('head', 'drawdown', 'concentration'):
        raise ValueError('Unknown comparison quantity')
    compatible(a, b)
    ia, ib = (saved_index(d.heads.time_axis, time) for d in (a, b))
    va, vb = field(a, ia), field(b, ib)
    if kind == 'drawdown':
        if baseline_a is None or baseline_b is None:
            raise ValueError('Drawdown comparison requires explicit steady baselines for both scenarios')
        compatible(a, baseline_a); compatible(b, baseline_b)
        if len(baseline_a.heads.time_axis) != 1 or len(baseline_b.heads.time_axis) != 1:
            raise ValueError('Each baseline must contain one explicit steady state')
        va, vb = field(baseline_a, 0) - va, field(baseline_b, 0) - vb
    out = np.ma.masked_invalid(vb - va)
    if not out.count():
        raise ValueError('No jointly valid cells at this saved time')
    return out, ia, ib


@dataclass
class Comparison:
    values: np.ma.MaskedArray
    delr: np.ndarray
    delc: np.ndarray
    metadata: dict


def compare(path_a, path_b, *, kind='head', time, layer=1, component=None, baseline_a=None, baseline_b=None):
    from .mf6_adapter import MF6Adapter
    from pump_viewer.io.mt3dms import component_dataset
    from pump_viewer.ui.model import load_baseline
    if kind not in ('head', 'drawdown', 'concentration'):
        raise ValueError('Unknown comparison quantity')
    if kind != 'drawdown' and (baseline_a or baseline_b):
        raise ValueError('Baselines are only used for drawdown')
    if kind != 'concentration' and component:
        raise ValueError('Component is only used for concentration')
    with ExitStack() as stack:
        def own(ds):
            stack.callback(ds.close)
            return ds
        a, b = own(MF6Adapter(path_a).load()), own(MF6Adapter(path_b).load())
        compatible(a, b)
        ba = bb = None
        units = 'm'
        if kind == 'concentration':
            def select(ds):
                inv = getattr(ds.metadata, 'gwt_inventory', None)
                matches = [c for c in inv.components if c.id == component] if inv and component else (inv.components if inv else [])
                if len(matches) != 1:
                    raise ValueError('Select one saved GWT component in both scenarios')
                return matches[0]
            ca, cb = select(a), select(b)
            if ca.id != cb.id or ca.units != cb.units:
                raise ValueError('GWT component or units differ')
            component, units = ca.id, ca.units
            a, b = own(component_dataset(a, ca)), own(component_dataset(b, cb))
        elif kind == 'drawdown':
            if not baseline_a or not baseline_b:
                raise ValueError('Supply --baseline-a and --baseline-b (or the same explicit baseline twice)')
            ba, bb = own(load_baseline(a, baseline_a)), own(load_baseline(b, baseline_b))
        if not 1 <= layer <= a.grid.nlay:
            raise ValueError('Layer outside grid (1-based)')
        values, ia, ib = difference(a, b, time, kind, ba, bb)
        plane = values[layer-1].copy()
        if not plane.count():
            raise ValueError('Selected layer contains no jointly valid cells')
        limit = float(np.max(np.abs(plane.compressed())))
        meta = dict(quantity=kind, convention='B - A', units=units, component=component,
                    scenario_a=str(Path(path_a).resolve()), scenario_b=str(Path(path_b).resolve()),
                    baseline_a=str(Path(baseline_a).resolve()) if baseline_a else None,
                    baseline_b=str(Path(baseline_b).resolve()) if baseline_b else None,
                    totim=float(time), totim_a=a.heads.time_axis.by_index(ia).totim,
                    totim_b=b.heads.time_axis.by_index(ib).totim, time_unit=a.metadata.time_unit.value,
                    index_a=ia, index_b=ib, layer=layer, statistics_layer=stats(plane),
                    statistics_all_layers=stats(values), color_limits=[-limit, limit] if limit else [-1.,1.],
                    color_scale='symmetric per selected layer; zero centered',
                    coordinate_system='local model coordinates, row 1 at top; no reprojection',
                    statistics_weighting='unweighted per jointly valid cell',
                    excluded_layer=int(plane.size-plane.count()), excluded_all_layers=int(values.size-values.count()),
                    origin=[a.transform.x_origin,a.transform.y_origin], rotation_deg=a.transform.rotation_deg,
                    concentration_units_note='User must verify identical mass/volume units and species' if kind=='concentration' else None)
        return Comparison(plane, a.grid.delr.copy(), a.grid.delc.copy(), meta)


def render_png(result, target):
    from matplotlib.figure import Figure
    from matplotlib.backends.backend_agg import FigureCanvasAgg
    from matplotlib import colormaps
    fig = Figure(figsize=(10, 7))
    fig.subplots_adjust(left=0.11, right=0.92, bottom=0.12, top=0.90)
    canvas = FigureCanvasAgg(fig)
    ax = fig.add_subplot()
    m = result.metadata
    x = np.r_[0., np.cumsum(result.delr)]
    y = np.r_[0., np.cumsum(result.delc[::-1])]
    cmap = colormaps['RdBu_r'].copy(); cmap.set_bad('#bcbcbc')
    mesh = ax.pcolormesh(x, y, result.values[::-1], cmap=cmap, vmin=m['color_limits'][0], vmax=m['color_limits'][1], shading='flat')
    ax.set_aspect('equal'); ax.set_xlabel('Local X (m)'); ax.set_ylabel('Local Y (m)')
    fig.text(0.5, 0.015, 'Gray: inactive, dry or missing in either scenario. Blue: B < A. Red: B > A.', ha='center', fontsize=9)
    ax.set_title(f"{m['quantity'].capitalize()} difference B − A | layer {m['layer']} | {m['totim']:g} {m['time_unit']}")
    fig.colorbar(mesh, ax=ax, label=m['units'])
    canvas.print_png(target)


def export(result, path):
    path = Path(path)
    render_png(result, str(path))
    Path(str(path)+'.json').write_text(json.dumps(result.metadata, indent=2, allow_nan=False)+'\n', encoding='utf-8')
