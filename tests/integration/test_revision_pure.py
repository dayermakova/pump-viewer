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
