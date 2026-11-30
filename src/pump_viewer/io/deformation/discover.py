"""Inventory of IBS / SUB / SWT input and deformation output next to a MODFLOW/PMWIN project."""
from __future__ import annotations
from pathlib import Path
import numpy as np
from pump_viewer.core import BoundaryConditions, ModelDataset, ModelMetadata
from .model import (DeformationEntry, DeformationInventory, DeformationFileError, COMPACTION, SUBSIDENCE,
                    LAYER_TEXTS, SURFACE_TEXTS, SYSTEM_TEXTS, COMPACTION_NOT_FOUND, SUBSIDENCE_NOT_FOUND)
from .binary import scan_records, build_result, DeformationSource

PACKAGES = {'IBS': 'Interbed Storage input', 'SUB': 'Subsidence and Aquifer-System Compaction input',
            'SWT': 'Subsidence (water-table aquifers) input'}
OUTPUT_SUFFIXES = ('.sub_out', '.subsubout', '.subcommlout', '.compaction', '.subsidence', '.ibs_out',
                   '.swt_out', '.ibs', '.sub', '.swt')
DEFORMATION_TEXTS = LAYER_TEXTS | SURFACE_TEXTS | SYSTEM_TEXTS


def _size(p):
    try:
        return p.stat().st_size
    except OSError:
        return None


def _nam_refs(d):
    refs = []
    for nam in sorted(set(d.glob('*.nam')) | set(d.glob('*.NAM'))):
        try:
            for line in nam.read_text(errors='replace').splitlines():
                parts = line.split()
                if len(parts) >= 3 and not line.lstrip().startswith('#'):
                    refs.append((nam, parts[0].upper(), parts[-1]))
        except OSError:
            pass
    return refs


def _metres(length_unit):
    words = str(length_unit or '').strip().lower().split()   # e.g. 'metres (project convention)'
    return bool(words) and words[0] in ('m', 'meter', 'meters', 'metre', 'metres')


def discover_deformation(directory, grid_shape, length_unit='m'):
    d = Path(directory)
    entries, messages = [], []
    comp = subs = None
    src_units = 'm' if _metres(length_unit) else 'model length units'
    candidates = []
    for nam, ftype, fname in _nam_refs(d):
        target = d / fname
        if ftype in PACKAGES:
            entries.append(DeformationEntry(str(target), _size(target), f'{ftype} package ({nam.name})',
                                            PACKAGES[ftype], 'present (input only)' if target.exists() else 'missing'))
        elif ftype.startswith('DATA') and target.exists():
            candidates.append(target)
    if d.is_dir():
        for p in sorted(d.iterdir()):
            low = p.name.lower()
            if not p.is_file():
                continue
            if low.endswith(('.compaction_observation', '.subsidence_observation')):
                kind = 'compaction' if 'compaction' in low else 'subsidence'
                entries.append(DeformationEntry(str(p), _size(p), 'PMWIN7000 observation file',
                                                f'{kind} observation points', 'points only (no measurements)'))
            elif low.endswith(OUTPUT_SUFFIXES) or low == 'interbed.dat':
                candidates.append(p)
    inputs = {Path(e.path).resolve() for e in entries if e.status.startswith('present')}
    seen = set()
    for p in candidates:
        if p.resolve() in seen:
            continue
        seen.add(p.resolve())
        try:
            recs, precision = scan_records_quick(p)
        except DeformationFileError as exc:
            if p.resolve() in inputs or _is_text(p):
                if p.resolve() not in inputs:
                    entries.append(DeformationEntry(str(p), _size(p), 'text file', 'deformation input / settings',
                                                    'text (settings), not a results file'))
                continue
            if p.name.lower().endswith(OUTPUT_SUFFIXES) or p.name.lower() == 'interbed.dat':
                entries.append(DeformationEntry(str(p), _size(p), 'binary (expected deformation)', 'deformation output',
                                                f'error: {exc}'))
                messages.append(str(exc))
            continue
        if recs is None:
            continue    # e.g. a head file: not deformation
        texts = sorted({h['text'] for _o, h in recs})
        status = []
        try:
            for t in texts:
                if t in SURFACE_TEXTS and subs is None:
                    subs = build_result(p, recs, precision, SUBSIDENCE, t, grid_shape, src_units)
                    status.append(f'{t}: {len(subs.records)} steps')
                elif t in LAYER_TEXTS and comp is None:
                    comp = build_result(p, recs, precision, COMPACTION, t, grid_shape, src_units)
                    status.append(f'{t}: {len(comp.records)} steps, layers {list(comp.layers_present)}')
                elif t in SYSTEM_TEXTS:
                    status.append(f'{t}: interbed-system / other array, not mapped to model layers')
            entries.append(DeformationEntry(str(p), _size(p), f'MODFLOW binary arrays ({precision})',
                                            'deformation output', 'read: ' + '; '.join(status)))
        except DeformationFileError as exc:
            entries.append(DeformationEntry(str(p), _size(p), f'MODFLOW binary arrays ({precision})',
                                            'deformation output', f'error: {exc}'))
            messages.append(str(exc))
    if comp is None:
        messages.append(COMPACTION_NOT_FOUND)
    if subs is None:
        messages.append(SUBSIDENCE_NOT_FOUND)
    return DeformationInventory(str(d), entries, comp, subs, messages)


def _is_text(p):
    with open(p, 'rb') as fh:
        head = fh.read(512)
    try:
        head.decode('ascii')
    except UnicodeDecodeError:
        return False
    return b'\x00' not in head


def scan_records_quick(p):
    """Full record index if the first array TEXT is a deformation label; (None, None) otherwise."""
    from .binary import _hdr_dtype, _plausible
    with open(p, 'rb') as fh:
        head = fh.read(64)
    for real in ('<f4', '<f8'):
        dt = _hdr_dtype(real)
        if len(head) >= dt.itemsize:
            h = np.frombuffer(head[:dt.itemsize], dt)[0]
            if _plausible(h):
                if h['text'].decode('ascii').strip() not in DEFORMATION_TEXTS:
                    return None, None
                return scan_records(p)
    raise DeformationFileError(f'{p.name}: not a MODFLOW binary array file (unrecognised header)')


def deformation_dataset(pump, result, units='m'):
    """Dataset whose values are one deformation quantity (display units m or mm).

    Flow geometry is reused unchanged; the time axis is the file's own; no IBOUND / dry
    masking (a dry MODFLOW cell is not automatically invalid for compaction); only
    missing records (NaN) are hidden. Values are never re-signed or differenced.
    """
    if units not in ('m', 'mm'):
        raise ValueError('units must be m or mm')
    if units == 'mm' and result.source_units != 'm':
        raise ValueError('mm needs a source in metres; project length unit is not confirmed as m')
    src = DeformationSource(result, pump.metadata.time_unit, 1000.0 if units == 'mm' else 1.0)
    md = ModelMetadata(
        name=f'{pump.metadata.name} | {result.kind}',
        source_format=f'{pump.metadata.source_format} | MODFLOW {result.kind}',
        length_unit=pump.metadata.length_unit, time_unit=pump.metadata.time_unit,
        source_files=tuple(pump.metadata.source_files) + (result.path,),
        warnings=result.warnings, adapter_version='pump_viewer.io.deformation', hdry=None, hnoflo=None)
    md.quantity = result.kind
    md.quantity_units = units if result.source_units == 'm' else result.source_units
    return ModelDataset(pump.grid, pump.transform, BoundaryConditions(np.ones(result.shape, dtype=np.int64)), src, md)
