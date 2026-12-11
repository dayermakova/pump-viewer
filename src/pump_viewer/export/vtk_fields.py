"""Original cell fields and a fixed drawdown-reference snapshot."""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
from pathlib import Path
import numpy as np

from pump_viewer.analysis.drawdown import DrawdownService
from pump_viewer.analysis.masks import HeadValidity


@dataclass(frozen=True)
class DrawdownReferenceSnapshot:
    baseline: object
    heads: np.ndarray
    valid: np.ndarray
    info: dict


def _validity(dataset, heads):
    return HeadValidity.classify(heads, dataset.boundaries.ibound,
        hdry=dataset.metadata.hdry, hnoflo=dataset.metadata.hnoflo)


def _masked_values(values, valid):
    raw = np.ma.getdata(values)
    dtype = raw.dtype if raw.dtype.kind == 'f' and raw.dtype.itemsize in (4,8) else np.float64
    result = np.array(raw, dtype=np.dtype(dtype).newbyteorder('='), copy=True)
    result[~valid] = np.nan
    return result


def capture_drawdown_reference(dataset, baseline, mapping, indices):
    """Validate once, require one fixed reference across the selected series."""
    report = DrawdownService().validate_pair(dataset, baseline)
    if not report.ok:
        raise ValueError('Reference incompatible: ' + '; '.join(report.violations))
    base_indices = {mapping.baseline_index(i, dataset, baseline) for i in indices}
    if len(base_indices) != 1:
        raise ValueError('VTK core export requires one fixed drawdown reference, not a time-varying baseline.')
    base_index = base_indices.pop()
    heads = np.ma.array(baseline.get_heads(base_index), copy=True)
    valid = _validity(baseline, heads).valid
    if not valid.any():
        raise ValueError('The selected reference contains no valid heads.')
    heads.setflags(write=False)
    valid.setflags(write=False)
    prov = baseline.metadata.geometry_provenance
    token = prov.get('reference_token', '')
    source_index = None
    if token == '@first-saved':
        kind, source_index = 'first_saved', 0
    elif token == '@strt':
        kind = 'strt'
        initial = dataset.metadata.starting_heads
        if initial is None:
            raise ValueError('STRT reference has no starting-head source.')
        initial_valid = _validity(dataset, initial).valid
        if not np.array_equal(initial_valid, valid) or not np.array_equal(
                np.ma.getdata(initial)[valid], np.ma.getdata(heads)[valid]):
            raise ValueError('Reference provenance does not match starting heads.')
    elif token.startswith(('@saved:', '@steady:')):
        kind = 'steady_period' if token.startswith('@steady:') else 'saved_time'
        _, index, time = token.split(':')
        source_index = int(index)
        point = dataset.heads.time_axis.by_index(source_index)
        if point.totim != float(time):
            raise ValueError('Reference saved TOTIM no longer matches the source time axis.')
        if kind == 'steady_period' and point.kper not in dataset.metadata.steady_periods:
            raise ValueError('Reference is not in a confirmed steady input period.')
    else:
        kind = 'external'
    totim = None
    if source_index is not None:
        ref = dataset.get_heads(source_index)
        ref_valid = _validity(dataset, ref).valid
        if not np.array_equal(ref_valid, valid) or not np.array_equal(np.ma.getdata(ref)[valid], np.ma.getdata(heads)[valid]):
            raise ValueError('Reference provenance does not match the saved source frame.')
        totim = float(dataset.heads.time_axis.by_index(source_index).totim)
    # External NPZ/initial STRT may use a synthetic TimePoint(0): do not
    # describe that as a saved pumping TOTIM or a natural condition.
    digest = hashlib.sha256(_masked_values(heads, valid).astype('<f8').tobytes()).hexdigest()
    info = dict(kind=kind, source_index=source_index, totim=totim,
        label=prov.get('reference_label', 'User-supplied reference heads'),
        source_format=baseline.metadata.source_format,
        source_files=[Path(p).name for p in baseline.metadata.source_files],
        reference_array_sha256=digest, natural_background_verified=False,
        geometry_compatibility=('user asserted; dimensions checked, geometry not independently verified' if kind == 'external' else 'selected model grid'),
        reference_file_sha256=dict((Path(p).name, h) for p,h in baseline.metadata.source_hashes.items()),
        digest_encoding='C-order little-endian float64; invalid values canonical NaN',
        warnings=list(report.warnings))
    return DrawdownReferenceSnapshot(baseline, heads, valid, info)


def build_static_fields(dataset, geometry, reference=None):
    ids = geometry.cell_ids
    fields = dict(geometry.static_fields)
    bounds = dataset.boundaries.ibound
    if bounds.shape != dataset.grid.shape:
        raise ValueError('Boundary shape differs from grid.')
    if dataset.metadata.source_format == 'mf6':
        raw = dataset.metadata.idomain
        if raw is None or raw.shape != bounds.shape or np.any(raw < -1):
            raise ValueError('MF6 export requires the original DIS IDOMAIN array.')
        if not np.array_equal(raw > 0, bounds > 0):
            raise ValueError('MF6 IDOMAIN and viewer active mask disagree.')
        fields['idomain'] = raw.ravel()[ids].astype(raw.dtype.newbyteorder('='), copy=False)
        fields['active'] = (raw.ravel()[ids] > 0).astype(np.uint8)
    else:
        fields['ibound'] = bounds.ravel()[ids].astype(bounds.dtype.newbyteorder('='), copy=False)
        fields['active'] = (bounds.ravel()[ids] != 0).astype(np.uint8)
        fields['constant_head'] = (bounds.ravel()[ids] < 0).astype(np.uint8)
    if reference is not None:
        fields['reference_head'] = _masked_values(reference.heads, reference.valid).ravel()[ids]
        fields['reference_valid'] = reference.valid.ravel()[ids].astype(np.uint8)
        reference.info['exported_reference_array_sha256'] = hashlib.sha256(fields['reference_head'].astype('<f8').tobytes()).hexdigest()
    return fields


def build_frame_fields(dataset, time_index, geometry, selected_fields, reference=None):
    ids = geometry.cell_ids
    heads = np.asanyarray(dataset.get_heads(time_index))
    if heads.shape != dataset.grid.shape:
        raise ValueError('Head frame shape differs from grid.')
    masks = _validity(dataset, heads)
    fields = {
        'head_valid': masks.valid.ravel()[ids].astype(np.uint8),
        'dry': masks.dry.ravel()[ids].astype(np.uint8),
        'inactive': masks.inactive.ravel()[ids].astype(np.uint8),
        'missing': (masks.missing | masks.nonfinite).ravel()[ids].astype(np.uint8),
    }
    if 'head' in selected_fields:
        fields['head'] = _masked_values(heads, masks.valid).ravel()[ids]
    if 'drawdown' in selected_fields:
        if reference is None:
            raise ValueError('Drawdown requires a validated reference snapshot.')
        with np.errstate(over='ignore', invalid='ignore'):
            dd = np.asarray(np.ma.getdata(reference.heads), dtype=np.float64) - np.asarray(np.ma.getdata(heads), dtype=np.float64)
        valid = masks.valid & reference.valid & np.isfinite(dd)
        fields['drawdown'] = _masked_values(dd, valid).ravel()[ids]
        fields['drawdown_valid'] = valid.ravel()[ids].astype(np.uint8)
    return fields
