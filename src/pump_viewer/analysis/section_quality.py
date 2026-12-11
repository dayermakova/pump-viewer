"""Section-only quality policy: do not alter MODFLOW heads or module D masks."""
from __future__ import annotations
from dataclasses import dataclass
import re
import numpy as np
from .masks import HeadValidity
from .drawdown import DrawdownService


def _configured_layers(dataset, key):
    value = dataset.metadata.geometry_provenance.get(key)
    if value is None:
        return None
    layers = tuple(int(k) for k in value.split(','))
    if not layers or any(k < 0 or k >= dataset.grid.nlay for k in layers):
        raise ValueError('Configured layer outside grid')
    return layers


def target_layers(dataset):
    return _configured_layers(dataset, 'section_target_layers') or tuple(range(dataset.grid.nlay))


def checked_layers(dataset):
    """Layers for which below-bottom heads deserve a suspect flag."""
    configured = _configured_layers(dataset, 'section_checked_layers')
    if configured is not None:
        return configured
    text = dataset.metadata.geometry_provenance.get('layer_type', '')
    match = re.fullmatch(r'(BCF6?|LPF|UPW)\.(LAYCON|LAYTYP)=\[([\d,\s+-]+)\]', text)
    if not match:
        return ()
    try:
        types = [int(x) for x in match[3].split(',')]
    except ValueError:
        return ()
    if len(types) != dataset.grid.nlay:
        return ()
    return tuple(k for k, t in enumerate(types) if (t in (1, 3) if match[2]=='LAYCON' else t != 0))


def below_bottom(values, bottom):
    # Float32 MODFLOW heads may differ from geometry by a few ulps.
    tolerance = np.maximum(1e-5, 4*np.finfo(np.float32).eps*np.maximum(1., np.abs(bottom)))
    return values < bottom - tolerance


def suspect_mask(dataset, values, bottom, valid):
    result = np.zeros(values.shape, dtype=bool)
    for k in checked_layers(dataset):
        result[k] = valid[k] & below_bottom(values[k], bottom[k])
    return result


def quality_masks(dataset, heads, drawdown, bottom, head_valid):
    """Supports full grid or section slices; baseline reconstructed only on D-valid cells."""
    h = np.asarray(np.ma.getdata(heads), dtype=np.float64)
    suspect = suspect_mask(dataset, h, bottom, head_valid)
    if drawdown is None:
        return suspect, None, None
    d = np.asarray(np.ma.getdata(drawdown), dtype=np.float64)
    joint = head_valid & ~np.ma.getmaskarray(drawdown) & np.isfinite(d)
    # D already validated and masked both scenarios; no additional source read on GUI thread.
    base = np.full(h.shape, np.nan)
    base[joint] = h[joint] + d[joint]
    base_suspect = suspect_mask(dataset, base, bottom, joint)
    return suspect, base_suspect, base


@dataclass(frozen=True)
class SectionScale:
    robust: tuple[float, float] | None
    global_range: tuple[float, float] | None
    layers: tuple[int, ...]
    percentile: float
    frames: int
    active_count: int
    suspect_count: int


@dataclass(frozen=True)
class SectionHeadScale:
    robust: tuple[float, float] | None
    layers: tuple[int, ...]
    percentile: float
    frames: int
    active_count: int
    suspect_count: int


def scan_section_head_scale(pump, *, percentile=99.8, layers=None):
    """Robust fixed head envelope for active target layers over all saved frames.

    Each frame contributes its central percentile interval; the final range is
    the union of those intervals. This mirrors the H Δh scale policy without
    allowing unrelated aquitards or isolated extremes to dominate the legend.
    """
    if not np.isfinite(percentile) or not 0 < percentile <= 100:
        raise ValueError('Section head percentile must be in (0, 100]')
    layers = target_layers(pump) if layers is None else tuple(layers)
    if not layers or len(set(layers)) != len(layers) or any(not 0 <= k < pump.grid.nlay for k in layers):
        raise ValueError('Invalid section target layers')
    g = pump.grid
    thickness = np.stack([g.layer_top(k)-g.layer_bottom(k) for k in range(g.nlay)]) > 0
    active = pump.boundaries.ibound > 0
    selection = np.zeros(g.nlay, dtype=bool); selection[list(layers)] = True
    robust = None
    count = suspect_count = 0
    for index in range(len(pump.heads.time_axis)):
        heads = pump.get_heads(index)
        from pump_viewer.qc import field_validity
        q = field_validity(pump, heads)              # porosity: Zero/Suspect/Missing excluded (POR-01)
        valid = q.valid
        suspect = suspect_mask(pump, heads, g.botm, valid) | q.suspect | q.zero
        selected = valid & ~suspect & thickness & active & selection[:,None,None]
        values = np.asarray(np.ma.getdata(heads), dtype=np.float64)[selected]
        count += int(values.size)
        suspect_count += int(np.count_nonzero(valid & suspect & thickness & active & selection[:,None,None]))
        if values.size:
            tail = (100.0-float(percentile))/2.0
            lo, hi = np.percentile(values, [tail,100.0-tail])
            pair = (float(lo),float(hi))
            robust = pair if robust is None else (min(robust[0],pair[0]),max(robust[1],pair[1]))
    return SectionHeadScale(robust, tuple(layers), float(percentile),
                            len(pump.heads.time_axis), count, suspect_count)


def scan_section_scale(pump, baseline, mapping, *, percentile=99.8, layers=None):
    """Fixed envelope of per-frame central percentiles, no unbounded time arrays.

    Robust mode uses positive IBOUND, target layers, positive thickness and QC.
    Global mode uses all D-valid cells (including constant heads), excluding QC.
    """
    if not np.isfinite(percentile) or not 0 < percentile <= 100:
        raise ValueError('Section percentile must be in (0, 100]')
    layers = target_layers(pump) if layers is None else tuple(layers)
    if not layers or len(set(layers)) != len(layers) or any(not 0 <= k < pump.grid.nlay for k in layers):
        raise ValueError('Invalid section target layers')
    service = DrawdownService()
    g = pump.grid
    thickness = np.stack([g.layer_top(k)-g.layer_bottom(k) for k in range(g.nlay)]) > 0
    active = pump.boundaries.ibound > 0
    selection = np.zeros(g.nlay, dtype=bool); selection[list(layers)] = True
    robust = global_range = None
    count = suspect_count = 0
    def union(a, b):
        return b if a is None else (min(a[0], b[0]), max(a[1], b[1]))
    for i in range(len(pump.heads.time_axis)):
        heads = pump.get_heads(i)
        dd = service.calculate(pump, baseline, mapping, i)
        hv = HeadValidity.classify(heads, pump.boundaries.ibound,
                   hdry=pump.metadata.hdry, hnoflo=pump.metadata.hnoflo).valid
        s, bs, _ = quality_masks(pump, heads, dd, g.botm, hv)
        joint = hv & ~np.ma.getmaskarray(dd) & np.isfinite(np.ma.getdata(dd)) & thickness
        suspect_count += int(np.count_nonzero(joint & (s | bs)))
        joint &= ~(s | bs)
        raw = np.ma.getdata(dd)
        all_values = raw[joint]
        if all_values.size:
            global_range = union(global_range, (float(all_values.min()), float(all_values.max())))
        values = raw[joint & active & selection[:,None,None]]
        count += values.size
        if values.size:
            tail = (100-percentile)/2
            lo, hi = np.percentile(values, [tail,100-tail])
            robust = union(robust, (float(lo),float(hi)))
    return SectionScale(robust, global_range, layers, float(percentile), len(pump.heads.time_axis), int(count), suspect_count)


def scale_label(result, mode):
    if mode == 'global':
        return 'all layers/frames, QC, min–max'
    layers = ','.join(str(k+1) for k in result.layers)
    return f'QC, active L{layers}, p{result.percentile:g}, all frames'


def profile_statistics(profile, dataset):
    """JSON-safe audit of actual selected frame, before and after section QC."""
    g = profile.geometry
    def stats(a):
        a = np.asarray(a, dtype=float); a = a[np.isfinite(a)]
        return None if not a.size else {'min':float(a.min()), 'max':float(a.max()),
                'p01':float(np.percentile(a,1)), 'p50':float(np.percentile(a,50)),
                'p99':float(np.percentile(a,99)), 'count':int(a.size)}
    layers = []
    for k in range(g.top.shape[0]):
        h = profile.raw_heads[k]
        row = {'layer':k+1, 'samples':len(g.rows), 'dry':int(profile.dry[k].sum()),
               'inactive':int(profile.inactive[k].sum()), 'suspect_head':int(profile.suspect[k].sum()),
               'head_missing_other':int(np.count_nonzero(~profile.raw_valid[k] & ~profile.dry[k] & ~profile.inactive[k])),
               'below_bottom_head':int(np.count_nonzero(profile.raw_valid[k] & below_bottom(h,g.bottom[k]))),
               'raw_head':stats(h[profile.raw_valid[k]]), 'shown_head':stats(profile.heads[k]),
               'bottom':stats(g.bottom[k]), 'top':stats(g.top[k]),
               'zero_heads':int(np.count_nonzero(profile.raw_valid[k] & (h==0)))}
        if profile.drawdown is not None:
            row.update(raw_drawdown=stats(profile.raw_drawdown[k]), shown_drawdown=stats(profile.drawdown[k]),
                       reconstructed_baseline=stats(profile.baseline_heads[k]),
                       suspect_baseline=int(profile.baseline_suspect[k].sum()),
                       below_bottom_baseline=int(np.count_nonzero(below_bottom(profile.baseline_heads[k],g.bottom[k]))))
            candidates = np.flatnonzero(np.isfinite(profile.raw_drawdown[k]))
            # Largest absolute raw differences, with coordinates and values for diagnosis.
            order = candidates[np.argsort(np.abs(profile.raw_drawdown[k,candidates]))[-5:][::-1]]
            row['largest_raw_abs_drawdown'] = [dict(row=int(g.rows[n])+1,column=int(g.columns[n])+1,
                distance=float(g.distance[n]), head=float(h[n]), baseline=float(profile.baseline_heads[k,n]),
                bottom=float(g.bottom[k,n]), top=float(g.top[k,n]), drawdown=float(profile.raw_drawdown[k,n]),
                suspect=bool(profile.suspect[k,n] or profile.baseline_suspect[k,n])) for n in order]
        layers.append(row)
    return {'model':dataset.metadata.name,'source_format':dataset.metadata.source_format,
            'totim':profile.totim,'time_index':profile.time_index,'line':g.line.description(),
            'head_source_path':str(getattr(dataset.heads,'path','') or ''),
            'hdry':dataset.metadata.hdry,'hnoflo':dataset.metadata.hnoflo,'target_layers':[k+1 for k in target_layers(dataset)],
            'checked_layers':[k+1 for k in checked_layers(dataset)], 'layers':layers,
            'feature_sources':list(g.features.sources),'feature_warnings':list(g.features.warnings),
            'markers':list(profile.markers)}
