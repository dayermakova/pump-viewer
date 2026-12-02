"""Static meshes with persistent MODFLOW source_cell_id (x fastest, south-to-north)."""
from __future__ import annotations
import numpy as np
from pump_viewer.analysis.lod import sample_ids
import pyvista as pv
from vtk.util.numpy_support import vtk_to_numpy


def source_cell_id(k, i, j, grid):
    return int(k * grid.nrow * grid.ncol + i * grid.ncol + j)


def decode_cell_id(identifier, grid):
    return tuple(int(v) for v in np.unravel_index(int(identifier), grid.shape))


def map_cells(values):
    """MODFLOW rows north-to-south -> VTK cells south-to-north, x fastest."""
    return np.ascontiguousarray(values[::-1, :]).ravel(order='C')


def map_grid(dataset):
    g = dataset.grid
    xedges = np.r_[0., np.cumsum(g.delr)]
    yedges = np.r_[0., np.cumsum(g.delc)]
    if not dataset.transform.col_zero_west: xedges = float(xedges[-1]) - xedges
    if not dataset.transform.row_zero_north: yedges = float(yedges[-1]) - yedges
    x, y = np.meshgrid(xedges, yedges, indexing='ij')
    theta = np.deg2rad(dataset.transform.rotation_deg)
    xx = dataset.transform.x_origin + x*np.cos(theta) - y*np.sin(theta)
    yy = dataset.transform.y_origin + x*np.sin(theta) + y*np.cos(theta)
    mesh = pv.StructuredGrid(xx, yy, np.zeros_like(xx))
    ids = np.arange(g.nrow*g.ncol, dtype=np.int64).reshape(g.nrow,g.ncol)
    mesh.cell_data['source_cell_id'] = map_cells(ids)
    mesh.cell_data['value'] = np.zeros(mesh.n_cells)
    return mesh


def block_layer(dataset, k, ve=1., cutaway=True, max_cells=None):
    """One volumetric hexahedral layer, with inactive cells and optional NE quarter removed."""
    g = dataset.grid
    transform = dataset.transform
    rows = slice(None, None, -1 if transform.row_zero_north else 1)
    cols = slice(None, None, 1 if transform.col_zero_west else -1)
    xe = np.r_[0., np.cumsum(g.delr[cols])]
    ye = np.r_[0., np.cumsum(g.delc[rows])]
    # Corner elevations from adjacent cells: explicitly shared average, static only.
    def corners(field):
        a = np.pad(field[rows, cols], ((1,1),(1,1)), mode='edge')
        return (a[:-1,:-1]+a[1:,:-1]+a[:-1,1:]+a[1:,1:])*0.25
    top = corners(g.layer_top(k))
    bottom = corners(g.layer_bottom(k))
    x,y,z = [],[],[]
    xx,yy = np.meshgrid(xe,ye,indexing='ij')
    transform = dataset.transform
    angle = np.deg2rad(transform.rotation_deg)
    xxw = transform.x_origin + xx*np.cos(angle) - yy*np.sin(angle)
    yyw = transform.y_origin + xx*np.sin(angle) + yy*np.cos(angle)
    low = float(np.min(g.botm))
    # transpose row-major corner grid (south-to-north, west-to-east) to x,y.
    for surf in (bottom, top):
        x.append(xxw); y.append(yyw); z.append(low + (surf.T-low)*ve)
    ids = (k*g.nrow*g.ncol + np.arange(g.nrow*g.ncol).reshape(g.nrow,g.ncol))
    ordered_ids=ids[rows, cols].ravel()
    active = (dataset.boundaries.ibound[k, rows, cols] != 0).ravel()
    if cutaway:
        ci = np.repeat(np.arange(g.nrow-1,-1,-1),g.ncol)
        cj = np.tile(np.arange(g.ncol),g.nrow)
        active &= ~((cj >= g.ncol//2) & (ci < g.nrow//2))
    count=int(active.sum())
    if max_cells is not None and count>max_cells:
        selected=sample_ids(active,max_cells); iy,ix=np.divmod(selected,g.ncol)
        # Explicit original hexahedra, no averaging of field values.
        px=np.stack(x,axis=2); py=np.stack(y,axis=2); pz=np.stack(z,axis=2)
        corners=[]
        for dx,dy,dz in ((0,0,0),(1,0,0),(1,1,0),(0,1,0),(0,0,1),(1,0,1),(1,1,1),(0,1,1)):
            corners.append(np.column_stack((px[ix+dx,iy+dy,dz],py[ix+dx,iy+dy,dz],pz[ix+dx,iy+dy,dz])))
        pts=np.stack(corners,axis=1).reshape(-1,3)
        cells=np.column_stack((np.full(len(selected),8,dtype=np.int64),np.arange(len(selected)*8,dtype=np.int64).reshape(-1,8))).ravel()
        mesh=pv.UnstructuredGrid(cells,np.full(len(selected),int(pv.CellType.HEXAHEDRON),dtype=np.uint8),pts)
        mesh.cell_data['source_cell_id']=ordered_ids[selected]
        mesh.cell_data['value']=np.zeros(len(selected))
    else:
        mesh = pv.StructuredGrid(np.stack(x,axis=2), np.stack(y,axis=2), np.stack(z,axis=2))
        mesh.cell_data['source_cell_id'] = ordered_ids
        mesh.cell_data['value'] = np.zeros(mesh.n_cells)
        if not np.all(active): mesh = mesh.extract_cells(np.flatnonzero(active))
    mesh.field_data['pv_source_cells']=[count]
    mesh.field_data['pv_displayed_cells']=[mesh.n_cells]
    # Keep true hexahedral cells, including interior cells, for reliable picking.
    if mesh.n_cells:
        mesh.field_data['original_z'] = (np.asarray(mesh.points[:,2])-low)/ve + low
    return mesh


def set_values(mesh, values, valid, *, map_view=False):
    """In-place scalar-array update; NaN is excluded with LUT nan_color."""
    ids = np.asarray(mesh.cell_data['source_cell_id'], dtype=np.int64)
    if map_view:
        indices = ids
    else:
        indices = ids
    flat = np.asarray(values,dtype=np.float64).reshape(-1)
    good = np.asarray(valid,dtype=bool).reshape(-1)
    output = np.where(good[indices], flat[indices], np.nan)
    vtk_array = mesh.GetCellData().GetArray('value')
    np.copyto(vtk_to_numpy(vtk_array), output)
    mesh.GetCellData().GetArray('value').Modified()
    mesh.GetCellData().Modified()
    mesh.Modified()


def pick_map(dataset, x_world, y_world, k):
    x,y = dataset.transform.world_to_model(x_world,y_world)
    g = dataset.grid
    totalx, totaly = float(np.sum(g.delr)),float(np.sum(g.delc))
    if not (0 <= x < totalx and 0 <= y < totaly): return None
    if not dataset.transform.col_zero_west: x = totalx-x
    if dataset.transform.row_zero_north: y = totaly-y
    j = int(np.searchsorted(np.cumsum(g.delr), x, side='right'))
    i = int(np.searchsorted(np.cumsum(g.delc), y, side='right'))
    if i>=g.nrow or j>=g.ncol: return None
    return k,i,j
