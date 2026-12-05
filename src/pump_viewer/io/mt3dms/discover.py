"""Inventory of MT3DMS-related files next to a MODFLOW/PMWIN project."""
from __future__ import annotations
import re
from dataclasses import replace
from pathlib import Path
import numpy as np
from pump_viewer.core import BoundaryConditions, ModelDataset, ModelMetadata
from .model import (InventoryEntry, IcbundMask, TransportComponent, TransportInventory,
                    TransportFileError, MODEL_UNITS, RESULTS_NOT_FOUND)
from .btn import read_icbund

_SPECIES = re.compile(r'^MT3D(\d{3})(S?)\.UCN$', re.I)


def _size(p):
    try:
        return p.stat().st_size
    except OSError:
        return None


def _name_file_refs(directory):
    """(ftype, fname) pairs from *.nam / *.mtnam files in the directory."""
    refs = []
    for nam in sorted(list(directory.glob('*.nam')) + list(directory.glob('*.mtnam')) + list(directory.glob('*.NAM'))):
        try:
            for line in nam.read_text(errors='replace').splitlines():
                parts = line.split()
                if len(parts) >= 3 and not line.lstrip().startswith('#'):
                    refs.append((nam, parts[0].upper(), parts[-1]))
        except OSError:
            continue
    return refs


def discover_transport(directory, grid_shape=None):
    d = Path(directory)
    entries, comps, messages = [], [], []
    files = sorted(p for p in d.iterdir() if p.is_file()) if d.is_dir() else []
    refs = _name_file_refs(d)
    # Files referenced by name files with transport meaning.
    btn_path = btn_nam = None
    for nam, ftype, fname in refs:
        target = d / fname
        if ftype == 'BTN':
            btn_path, btn_nam = target, nam
        low = fname.lower()
        if ftype == 'BTN' or low.endswith('.flo') or low.endswith('.ucn') or ftype in ('FTL', 'LMT6'):
            purpose = {'BTN': 'MT3DMS basic transport input (ICBUND)'}.get(
                ftype, 'MODFLOW→MT3DMS flow-transport link file' if low.endswith('.flo') else 'transport file')
            entries.append(InventoryEntry(str(target), _size(target), f'referenced in {nam.name} as {ftype}', purpose,
                                          'present' if target.exists() else 'missing'))
    for p in files:
        low = p.name.lower()
        if low.endswith('.btn') and btn_path is None:
            btn_path = p
        if low.endswith('.mt3dms'):
            entries.append(InventoryEntry(str(p), _size(p), 'PMWIN binary settings', 'PMWIN MT3DMS dialog settings',
                                          'present (not decoded; not a result file)'))
        elif low.endswith('.conc_observation'):
            entries.append(InventoryEntry(str(p), _size(p), 'PMWIN7000 observation file',
                                          'concentration observation point definitions', 'read (coordinates only)'))
        elif low.endswith('.ucn'):
            m = _SPECIES.match(p.name)
            try:
                from .ucn import UcnComponentSource
                src = UcnComponentSource(p, grid_shape)
                comp = TransportComponent(
                    id=p.stem, name=p.name if not src.header_text else f'{p.name} ({src.header_text})',
                    path=str(p), units=MODEL_UNITS, species_index=int(m.group(1)) if m else None,
                    header_text=src.header_text,
                    metadata=dict(records=len(src.records), shape=src.shape, sorbed=bool(m and m.group(2))))
                src.close()
                comps.append(comp)
                entries.append(InventoryEntry(str(p), _size(p), 'MT3DMS UCN (binary)', 'concentration results',
                                              f'read: {len(src.records)} records, grid {src.shape}'))
            except TransportFileError as exc:
                entries.append(InventoryEntry(str(p), _size(p), 'MT3DMS UCN (binary)', 'concentration results',
                                              f'error: {exc}'))
                messages.append(str(exc))
    if btn_path is not None and not any(e.path == str(btn_path) for e in entries):
        entries.append(InventoryEntry(str(btn_path), _size(btn_path), 'MT3DMS BTN (text)',
                                      'MT3DMS basic transport input (ICBUND)',
                                      'present' if btn_path.exists() else 'missing'))
    mask = read_icbund(btn_path, grid_shape, btn_nam) if grid_shape is not None else IcbundMask(None, 'unknown', 'unknown')
    if btn_path is not None and grid_shape is None:
        mask = IcbundMask(None, str(btn_path), 'unknown (grid shape not given)')
    meta = getattr(mask, 'meta', {}) or {}
    for c in comps:
        c.mask = mask
        if 'cinact' in meta:
            c.cinact = meta['cinact']
        c.metadata.update({k: v for k, v in meta.items() if k != 'cinact'})
    if not comps:
        messages.insert(0, RESULTS_NOT_FOUND)
    if not mask.known:
        messages.append('Transport mask (ICBUND) unknown: ' + mask.status)
    comps.sort(key=lambda c: (c.species_index is None, c.species_index or 0, c.id))
    return TransportInventory(str(d), entries, comps, mask, messages)


def component_dataset(pump, component, source=None):
    """A ModelDataset whose 'heads' are this component's concentrations.

    Geometry and transform are shared with the flow model; the transport time
    axis comes from the UCN; the mask is ICBUND (never IBOUND). With unknown
    ICBUND every cell is kept and only the UCN inactive marker hides cells.
    """
    from .ucn import UcnComponentSource
    is_gwt = component.metadata.get("format") == "mf6-gwt"
    if source is None and is_gwt:
        from pump_viewer.io.modflow.mf6_transport import concentration_source
        source = concentration_source(component, pump)
    src = source or UcnComponentSource(component.path, (pump.grid.nlay, pump.grid.nrow, pump.grid.ncol),
                                       pump.metadata.time_unit)
    mask = component.mask
    icb = mask.icbund if mask is not None and mask.known else np.ones(src.shape, dtype=np.int64)
    cinact = component.cinact if component.cinact is not None else 1e30
    md = ModelMetadata(
        name=f'{pump.metadata.name} | {component.id}',
        source_format='mf6-gwt' if is_gwt else f'{pump.metadata.source_format} | MT3DMS UCN', length_unit=pump.metadata.length_unit,
        time_unit=pump.metadata.time_unit, source_files=tuple(pump.metadata.source_files) + (component.path,),
        warnings=tuple(() if mask is not None and mask.known else ('transport mask unknown (no ICBUND)',)),
        adapter_version='pump_viewer.io.mt3dms', hdry=-1e30 if is_gwt else None, hnoflo=cinact)
    md.quantity = 'concentration'
    md.quantity_units = component.units
    md.transport_component_id = component.id
    md.transport_mask_status = mask.status if mask is not None else 'unknown'
    return ModelDataset(pump.grid, pump.transform, BoundaryConditions(np.asarray(icb, dtype=np.int64)), src, md)
