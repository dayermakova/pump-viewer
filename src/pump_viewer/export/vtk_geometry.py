"""Exact cell-column geometry: no VE, surface averaging, cutaway or LOD."""
from __future__ import annotations

from dataclasses import dataclass
import numpy as np
from vtkmodules.util.numpy_support import get_numpy_array_type, numpy_to_vtk, numpy_to_vtkIdTypeArray
from vtkmodules.vtkCommonCore import VTK_ID_TYPE, vtkPoints
from vtkmodules.vtkCommonDataModel import vtkCellArray, vtkUnstructuredGrid, VTK_HEXAHEDRON

from pump_viewer.analysis.work import checkpoint
from .vtk_spec import require_structured_heads, selected_layers


@dataclass(frozen=True)
class VTKGeometry:
    mesh: vtkUnstructuredGrid
    cell_ids: np.ndarray  # zero-based, C-order original source indices
    static_fields: dict[str, np.ndarray]


def build_vtk_geometry(dataset, layers=None) -> VTKGeometry:
    """Build DIS hexahedra ordered by original MODFLOW layer/row/column.

    Each column uses its own horizontal cell top and bottom; unequal elevations
    across adjacent columns are not smoothed. Vertices are shared only when
    all three coordinates coincide exactly. Pinched lower cells are retained
    as collapsed hexahedra, explicitly marked geometry_valid=0.
    """
    require_structured_heads(dataset)
    g, t = dataset.grid, dataset.transform
    g.validate()
    t.validate()
    if t.grid is not g:
        raise ValueError('Coordinate transform does not reference the model grid.')
    layers = selected_layers(g, layers)
    checkpoint('Building physical DIS geometry…')
    cells_per_layer = g.nrow * g.ncol
    ids = np.concatenate([np.arange((k-1)*cells_per_layer, k*cells_per_layer, dtype=np.int64) for k in layers])
    k, i, j = np.unravel_index(ids, g.shape)
    # GridTransform.cell_corners validates the full grid per call. Reproduce
    # its documented edge orientation in bulk, then apply its affine transform.
    xe = np.r_[0., np.cumsum(g.delr, dtype=np.float64)]
    ye = np.r_[0., np.cumsum(g.delc, dtype=np.float64)]
    if not t.col_zero_west:
        xe = xe[-1] - xe
    if t.row_zero_north:
        ye = ye[-1] - ye
    west, east = np.minimum(xe[j], xe[j+1]), np.maximum(xe[j], xe[j+1])
    south, north = np.minimum(ye[i], ye[i+1]), np.maximum(ye[i], ye[i+1])
    x = np.column_stack((west, east, east, west))
    y = np.column_stack((south, south, north, north))
    theta = np.deg2rad(t.rotation_deg)
    xx = t.x_origin + np.cos(theta)*x - np.sin(theta)*y
    yy = t.y_origin + np.sin(theta)*x + np.cos(theta)*y
    # Protect against overflow or a coordinate offset that collapses cells
    # below floating-point resolution.
    area = ((xx[:,1]-xx[:,0])*(yy[:,3]-yy[:,0]) -
            (yy[:,1]-yy[:,0])*(xx[:,3]-xx[:,0]))
    if not np.all(np.isfinite(area) & (area > 0)):
        raise ValueError('Transformed horizontal cell geometry is nonfinite or collapsed.')
    top = np.concatenate([g.layer_top(n-1).ravel(order='C') for n in layers])
    bottom = np.concatenate([g.layer_bottom(n-1).ravel(order='C') for n in layers])
    geometry_valid = top > bottom
    # VTK_HEXAHEDRON: SW SE NE NW bottom; then same order on top.
    corners = np.empty((len(ids), 8, 3), dtype=np.float64)
    corners[:, :4, 0] = corners[:, 4:, 0] = xx
    corners[:, :4, 1] = corners[:, 4:, 1] = yy
    corners[:, :4, 2] = bottom[:, None]
    corners[:, 4:, 2] = top[:, None]
    if not np.isfinite(corners).all():
        raise ValueError('Nonfinite VTK vertex coordinates.')
    del x, y, xx, yy, west, east, south, north, area, xe, ye
    checkpoint('Sharing exactly coincident VTK vertices…')
    xyz, inverse = np.unique(corners.reshape(-1, 3), axis=0, return_inverse=True)
    del corners
    checkpoint()
    # VTK 9.7 removed numpy_support.VTK_ID_TYPE_SIZE. Resolve the actual
    # vtkIdType dtype via the public mapping on both old and new VTK.
    idtype = np.dtype(get_numpy_array_type(VTK_ID_TYPE))
    if len(xyz) > np.iinfo(idtype).max or len(ids)*8 > np.iinfo(idtype).max:
        raise ValueError('Grid exceeds VTK connectivity index capacity.')
    connectivity = np.ascontiguousarray(inverse.ravel(), dtype=idtype)
    del inverse
    offsets = np.arange(0, 8*(len(ids)+1), 8, dtype=idtype)
    points = vtkPoints()
    points.SetData(numpy_to_vtk(np.ascontiguousarray(xyz), deep=True))
    cells = vtkCellArray()
    cells.SetData(numpy_to_vtkIdTypeArray(offsets, deep=True),
                  numpy_to_vtkIdTypeArray(connectivity, deep=True))
    mesh = vtkUnstructuredGrid()
    mesh.SetPoints(points)
    # Explicit cell types, not VTK's implicit constant array: the ASCII XML
    # writer in VTK 9.6 can crash when iterating an implicit cell-type array.
    types = numpy_to_vtk(np.full(len(ids), VTK_HEXAHEDRON, dtype=np.uint8), deep=True)
    mesh.SetCells(types, cells)
    if mesh.GetNumberOfCells() != len(ids):
        raise RuntimeError('VTK geometry cell count differs from source mapping.')
    return VTKGeometry(mesh, ids, {
        'cell_id': ids, 'layer': (k+1).astype(np.int32),
        'row': (i+1).astype(np.int32), 'column': (j+1).astype(np.int32),
        'top_elevation': top, 'bottom_elevation': bottom,
        'geometry_valid': geometry_valid.astype(np.uint8),
    })
