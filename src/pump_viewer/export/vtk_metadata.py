"""Versioned scientific provenance and relative-path PVD collection."""
from __future__ import annotations

from dataclasses import dataclass
import json
from pathlib import Path
import xml.etree.ElementTree as ET

import numpy as np
from vtkmodules.util.numpy_support import numpy_to_vtk
from vtkmodules.vtkCommonCore import vtkStringArray

from pump_viewer import __version__
from pump_viewer.analysis.masks import EXTREME_HEAD_LIMIT

SCHEMA_VERSION = 1
_DESCRIPTIONS = {
    'cell_id': 'Original zero-based C-order cell identifier',
    'layer': 'Original one-based model layer', 'row': 'Original one-based row',
    'column': 'Original one-based column', 'top_elevation': 'Physical cell top',
    'bottom_elevation': 'Physical cell bottom', 'geometry_valid': 'Positive physical thickness',
    'ibound': 'Original classic MODFLOW IBOUND', 'idomain': 'Original MF6 DIS IDOMAIN',
    'constant_head': 'Classic negative IBOUND flag (not inferred for MF6)',
    'active': 'Model-domain active flag including classic constant-head cells',
    'inactive': 'Viewer inactive mask (MF6 IDOMAIN 0 and -1)',
    'dry': 'Confirmed HDRY marker flag (may overlap inactive)',
    'missing': 'Masked, nonfinite, unconfirmed extreme head or confirmed HNOFLO flag (may overlap other masks)',
    'head': 'Saved cell-centred hydraulic head; NaN when invalid',
    'head_valid': 'HeadValidity.valid', 'reference_head': 'Fixed selected reference head; NaN when invalid',
    'reference_valid': 'Reference head validity', 'drawdown': 'Reference head minus saved head; NaN when invalid',
    'drawdown_valid': 'Joint head/reference validity and finite difference',
}


@dataclass(frozen=True)
class VTKCollectionEntry:
    source_index: int
    totim: float
    kstp: int
    kper: int
    pertim: float
    sequence_id: int
    file: str


def collection_entry(axis, index: int, filename: str) -> VTKCollectionEntry:
    p = axis.by_index(index)
    return VTKCollectionEntry(index, float(p.totim), p.kstp, p.kper,
                              float(p.pertim), p.sequence_id, filename)


def _source_files(metadata):
    # Provenance without absolute workstation paths.
    return [{'name': Path(path).name, 'sha256': (metadata.source_hashes or {}).get(str(path))}
            for path in metadata.source_files]


def build_export_metadata(dataset, spec, geometry, reference, entries, array_types):
    t, md = dataset.transform, dataset.metadata
    return {
        'schema_version': SCHEMA_VERSION, 'pump_viewer_version': __version__,
        'dataset_type': 'VTK UnstructuredGrid / DIS hexahedra',
        'model_name': md.name, 'source_format': md.source_format,
        'source_files': _source_files(md),
        'source_dependency_inventory_complete': md.vtk_dependencies_complete,
        'privacy': 'Contains original scientific data and identifiers; not anonymized.',
        'source_grid_shape': [int(n) for n in dataset.grid.shape],
        'cell_count': int(len(geometry.cell_ids)),
        'point_count': int(geometry.mesh.GetNumberOfPoints()),
        'layers': list(spec.layers), 'fields': list(spec.fields),
        'array_types': dict(array_types),
        'field_definitions': {name: {'unit': md.length_unit if name in
            ('head', 'drawdown', 'reference_head', 'top_elevation', 'bottom_elevation') else None,
            'description': _DESCRIPTIONS[name]} for name in array_types},
        'association': 'cell_data',
        'cell_id_convention': 'zero-based C-order index: (layer*nrow+row)*ncol+column, zero-based indices',
        'layer_row_column_convention': 'one-based original MODFLOW indices',
        'time_index_convention': 'source_index, kstp and kper are zero-based; TOTIM and PERTIM are source values',
        'time_unit': dataset.heads.time_axis.unit.value,
        'length_unit': md.length_unit,
        'coordinates': {'crs': t.crs, 'origin': [float(t.x_origin), float(t.y_origin)],
            'rotation_deg': float(t.rotation_deg), 'row_zero_north': t.row_zero_north,
            'col_zero_west': t.col_zero_west, 'vertical_exaggeration': 1.0,
            'geometry_policy': 'flat per-cell top/bottom; no averaging or interpolation; exact coincident vertices shared'},
        'collapsed_cell_count': int(np.count_nonzero(geometry.static_fields['geometry_valid'] == 0)),
        'domain_policy': ('IDOMAIN > 0 active; 0 and -1 inactive/pass-through for head validity; CHD not classified'
                          if md.source_format == 'mf6' else 'IBOUND != 0 active, IBOUND < 0 constant head'),
        'mask_policy': 'confirmed HDRY/HNOFLO markers, nonfinite and masked values; extreme hydraulic heads excluded as missing unless confirmed dry; masks may overlap',
        'extreme_head_limit': EXTREME_HEAD_LIMIT,
        'hdry_override': spec.hdry,
        'hdry': None if md.hdry is None else float(md.hdry),
        'hnoflo': None if md.hnoflo is None else float(md.hnoflo),
        'drawdown_reference': None if reference is None else reference.info,
        'drawdown_formula': 'reference_head - head' if reference is not None else None,
        'encoding': spec.encoding, 'compression': spec.compression,
        'timesteps': [entry.__dict__ for entry in entries],
        'warnings': [*md.warnings,
            'Adjacent cells with unequal elevations can be topologically disconnected.',
            *(['Source dependency inventory is not independently complete.'] if not md.vtk_dependencies_complete else []),
            *(['HDRY marker is unknown; |h| >= 1e20 is excluded as missing, not classified as dry.'] if md.hdry is None else []),
            *(['HNOFLO marker is unknown; no no-flow threshold was inferred.'] if md.hnoflo is None else []),
            *(['Zero-thickness cells are retained with geometry_valid=0; exclude from volumetric calculations.']
              if np.any(geometry.static_fields['geometry_valid'] == 0) else [])],
    }


def attach_frame_metadata(mesh, dataset, entry, reference):
    fd = mesh.GetFieldData()
    fd.Initialize()
    def number(name, value, dtype):
        arr = numpy_to_vtk(np.asarray([value], dtype=dtype), deep=True)
        arr.SetName(name)
        fd.AddArray(arr)
    def text(name, value):
        arr = vtkStringArray()
        arr.SetName(name)
        arr.InsertNextValue(str(value))
        fd.AddArray(arr)
    number('schema_version', SCHEMA_VERSION, np.int32)
    number('totim', entry.totim, np.float64)
    number('TimeValue', entry.totim, np.float64)
    number('hdry_known', int(dataset.metadata.hdry is not None), np.uint8)
    number('extreme_head_limit', EXTREME_HEAD_LIMIT, np.float64)
    if dataset.metadata.hdry is not None:
        number('hdry', dataset.metadata.hdry, np.float64)
    number('hnoflo_known', int(dataset.metadata.hnoflo is not None), np.uint8)
    number('pertim', entry.pertim, np.float64)
    for key in ('kstp', 'kper', 'sequence_id', 'source_index'):
        number(key, getattr(entry, key), np.int64)
    text('time_unit', dataset.heads.time_axis.unit.value)
    text('length_unit', dataset.metadata.length_unit or 'unknown')
    text('crs', dataset.transform.crs or 'unknown / local model coordinates')
    text('pump_viewer_version', __version__)
    text('source_format', dataset.metadata.source_format)
    number('vertical_exaggeration', 1., np.float64)
    number('x_origin', dataset.transform.x_origin, np.float64)
    number('y_origin', dataset.transform.y_origin, np.float64)
    number('rotation_deg', dataset.transform.rotation_deg, np.float64)
    number('row_zero_north', int(dataset.transform.row_zero_north), np.uint8)
    number('col_zero_west', int(dataset.transform.col_zero_west), np.uint8)
    arr = numpy_to_vtk(np.asarray([dataset.grid.shape], dtype=np.int64), deep=True)
    arr.SetName('source_grid_shape'); fd.AddArray(arr)
    if reference is not None:
        info = reference.info
        text('reference_kind', info['kind'])
        text('reference_label', info['label'])
        text('reference_array_sha256', info['reference_array_sha256'])
        number('natural_background_verified', 0, np.uint8)
        if info['totim'] is not None:
            number('reference_totim', info['totim'], np.float64)
            number('reference_source_index', info['source_index'], np.int64)


def write_pvd(entries, destination):
    root = ET.Element('VTKFile', type='Collection', version='0.1', byte_order='LittleEndian')
    collection = ET.SubElement(root, 'Collection')
    for entry in entries:
        ET.SubElement(collection, 'DataSet', timestep=repr(entry.totim), group='', part='0', file=entry.file)
    tree = ET.ElementTree(root)
    ET.indent(tree, space='  ')
    tree.write(destination, encoding='utf-8', xml_declaration=True)


def write_json(data, destination):
    Path(destination).write_text(json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False) + '\n', encoding='utf-8')
