"""No GUI required for contour science and saved-time CLI selection."""
import numpy as np
import pytest
from pump_viewer.cli import _time_index
from pump_viewer.core import (StructuredGrid,GridTransform,BoundaryConditions,
    ModelDataset,ModelMetadata,TimeAxis,TimePoint,TimeUnit,ArrayHeadSource)


def synthetic():
    grid=StructuredGrid(1,3,3,np.ones(3)*10,np.ones(3)*10,
                        np.ones((3,3))*10,np.ones((1,3,3))*5)
    axis=TimeAxis((TimePoint(0,0,1,1,0),TimePoint(1,0,5,5,1)),TimeUnit.DAYS)
    dataset=ModelDataset(grid,GridTransform(grid),BoundaryConditions(np.ones(grid.shape,dtype=int)),
      ArrayHeadSource(np.zeros((2,*grid.shape)),axis),
      ModelMetadata('sample','synthetic','m',TimeUnit.DAYS))
    return dataset


def test_exact_time_only():
    axis=synthetic().heads.time_axis
    assert _time_index(axis,5)==1
    with pytest.raises(ValueError,match='not saved'):_time_index(axis,3)


def test_mask_aware_contours():
    from pump_viewer.ui.contours import contour_segments
    ds=synthetic()
    values=np.array([[0.,2.,4.],[0.,2.,4.],[0.,2.,4.]])
    levels=list(contour_segments(ds,values,np.ones((3,3),dtype=bool)))
    assert [v for v,_ in levels]==[1.,2.,3.]
    assert all(np.isfinite(coords).all() for _,coords in levels)
    mask=np.ones((3,3),dtype=bool)
    mask[:,1]=False
    assert list(contour_segments(ds,values,mask))==[]


def test_unknown_hdry_main_window_bundle_scale_and_contours():
    from pump_viewer.ui.model import compute_bundle
    from pump_viewer.ui.head_scale import scan_head_ranges
    from pump_viewer.ui.contours import contour_segments
    from pump_viewer.qc import field_validity
    from pump_viewer.analysis import BaselineMapping
    ds = synthetic()
    h = np.array([[[-1e30, 12., 14.], [10., 12., 14.], [10., 12., 14.]]])
    h2 = h.copy(); h2[0,0,0] = 1e30
    ds.heads = ArrayHeadSource(np.stack([h, h2]), ds.heads.time_axis)
    base = synthetic(); base.heads = ArrayHeadSource(np.stack([np.full_like(h, 15.)]*2), base.heads.time_axis)
    bundle = compute_bundle(ds, base, BaselineMapping(steady_baseline_index=0), 0, 1, 1)
    assert scan_head_ranges(ds) == ((10.,14.),)
    assert not bundle.valid_mask[0,0,0]
    assert bundle.drawdown.mask[0,0,0]
    assert bundle.drawdown.min() == 1. and bundle.drawdown.max() == 5.
    q = field_validity(ds, bundle.heads)
    assert q.missing[0,0,0] and not q.dry[0,0,0]
    levels = list(contour_segments(ds, bundle.heads[0], bundle.valid_mask[0]))
    assert [level for level, _ in levels] == [11., 12., 13.]
    assert all(np.isfinite(segments).all() for _, segments in levels)
    # The shared display pipeline must not reinterpret concentration as head.
    ds.metadata.quantity = 'concentration'
    assert field_validity(ds, h).valid.all()
