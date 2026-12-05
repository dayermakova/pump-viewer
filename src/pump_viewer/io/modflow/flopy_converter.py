"""Convert FloPy's classic Modflow model into Pump Viewer core objects."""
from __future__ import annotations
import json
import numpy as np
from pump_viewer.core import (StructuredGrid, GridTransform, BoundaryConditions,
                              ModelMetadata, ModelDataset, TimeUnit)
from .detector import LegacyModflowError
from pump_viewer.io.budget.service import model_budget_units

_TIME = {0: TimeUnit.UNKNOWN, 1: TimeUnit.SECONDS, 2: TimeUnit.MINUTES,
         3: TimeUnit.HOURS, 4: TimeUnit.DAYS, 5: TimeUnit.YEARS}


def _array(obj, dtype=None):
    return np.asarray(getattr(obj, 'array', obj), dtype=dtype)


class FloPyDatasetConverter:
    def convert(self, model, info, source, source_files, warnings=()):
        dis = model.get_package('DIS')
        bas = model.get_package('BAS6')
        propname = 'UPW' if info.variant == 'mfnwt' else ('LPF' if model.get_package('LPF') is not None else 'BCF6')
        prop = model.get_package(propname)
        if prop is None and propname == 'BCF6':
            prop = model.get_package('BCF')
        if dis is None or bas is None or prop is None:
            raise LegacyModflowError(f'{info.path}: FloPy did not load required package DIS/BAS6/{propname}')
        laycbd = _array(dis.laycbd, int)
        if np.any(laycbd):
            raise LegacyModflowError(f'{info.path}: LAYCBD ≠ 0: quasi-3D confining beds unsupported')
        itmuni, lenuni = int(dis.itmuni), int(dis.lenuni)
        if itmuni not in _TIME:
            raise LegacyModflowError(f'{info.path}: DIS ITMUNI={itmuni} unsupported')
        if lenuni not in (0, 2):
            raise LegacyModflowError(f'{info.path}: DIS LENUNI={lenuni}: only metres (2) and unspecified units (0) supported')
        if lenuni == 0:
            warnings = (*warnings, f'{info.path}: LENUNI=0: length unit unknown; no conversion performed')
        nlay, nrow, ncol = int(dis.nlay), int(dis.nrow), int(dis.ncol)
        grid = StructuredGrid(nlay, nrow, ncol, _array(dis.delr, np.float64),
                              _array(dis.delc, np.float64), _array(dis.top, np.float64),
                              _array(dis.botm, np.float64), laycbd)
        try:
            grid.validate()
        except Exception as exc:
            raise LegacyModflowError(f'{info.path}: invalid DIS geometry: {exc}') from exc
        mg = model.modelgrid
        x = float(getattr(mg, 'xoffset', 0.) or 0.)
        y = float(getattr(mg, 'yoffset', 0.) or 0.)
        rotation = float(getattr(mg, 'angrot', 0.) or 0.)
        transform = GridTransform(grid, x_origin=x, y_origin=y, rotation_deg=rotation)
        ibound = _array(bas.ibound, int)
        if ibound.shape != grid.shape:
            raise LegacyModflowError(f'{info.path}: BAS6 IBOUND has shape {ibound.shape}, expected {grid.shape}')
        layer_field = 'laycon' if propname in ('BCF', 'BCF6') else 'laytyp'
        layer_type = _array(getattr(prop, layer_field), int).reshape(-1).tolist()
        if len(layer_type) != nlay:
            raise LegacyModflowError(f'{info.path}: invalid length {layer_field.upper()}')
        hdry_obj = getattr(prop, 'hdry', None)
        hdry = None if hdry_obj is None else float(np.asarray(_array(hdry_obj)).flat[0])
        hnoflo_obj = getattr(bas, 'hnoflo', None)
        hnoflo = None if hnoflo_obj is None else float(np.asarray(_array(hnoflo_obj)).flat[0])
        if hdry is None:
            warnings = (*warnings, f'{info.path}: HDRY not confirmed by package {propname}')
        if hnoflo is None:
            warnings = (*warnings, f'{info.path}: HNOFLO not confirmed by package BAS6')
        provenance = {
            'dis': str(info.files('DIS')[0]),
            'stress_periods': json.dumps([{'perlen': float(a), 'nstp': int(b), 'tsmult': float(c),
                                           'steady': bool(d)} for a,b,c,d in zip(
                _array(dis.perlen), _array(dis.nstp), _array(dis.tsmult), _array(dis.steady))]),
            'layer_type': f'{propname}.{layer_field.upper()}={layer_type}',
            'transform': f'SW origin=({x}, {y}), rotation CCW={rotation}; CRS not assumed',
            'starting_heads': 'BAS6 STRT present; not used as natural baseline',
            'heads': str(source.path),
        }
        for name in ('WEL', 'CHD', 'GHB', 'RIV', 'DRN'):
            pkg = model.get_package(name)
            if pkg is not None:
                cells = []
                spd = getattr(pkg, 'stress_period_data', None)
                if spd is not None:
                    for period, records in getattr(spd, 'data', {}).items():
                        if records is None:
                            continue
                        for rec in records:
                            if all(k in rec.dtype.names for k in ('k', 'i', 'j')):
                                cells.append((int(period), int(rec['k']), int(rec['i']), int(rec['j'])))
                provenance[f'boundary_{name.lower()}'] = json.dumps(cells)
        for entry in info.entries:
            if entry.kind in ('DATA(BINARY)', 'DATA') and entry.filename.lower().endswith(('.ddn', '.cbc', '.bud', '.cbb')):
                provenance[f'output_{entry.unit}'] = f'{entry.kind}: {entry.filename}'
        metadata = ModelMetadata(name=info.path.stem, source_format=info.variant,
                                 length_unit='metres (LENUNI=2)' if lenuni == 2 else 'unknown (LENUNI=0)',
                                 time_unit=_TIME[itmuni], source_files=tuple(str(p) for p in source_files),
                                 warnings=tuple(warnings), geometry_provenance=provenance,
                                 adapter_version='legacy-modflow-f/1.0', hdry=hdry, hnoflo=hnoflo,
                                 budget_periods=tuple((float(a),int(b),float(c)) for a,b,c in zip(dis.perlen.array,dis.nstp.array,dis.tsmult.array)),
                                 budget_units=model_budget_units(model), starting_heads=_array(bas.strt),
                                 steady_periods=tuple(i for i,v in enumerate(_array(dis.steady)) if v))
        dataset = ModelDataset(grid, transform, BoundaryConditions(ibound), source, metadata)
        dataset.validate()
        return dataset
