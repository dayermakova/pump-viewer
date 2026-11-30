"""NPZ schema and no-STRT fallback, independent of GUI dependencies."""
import numpy as np
import pytest
from pump_viewer.core import (ArrayHeadSource, BoundaryConditions, GridTransform,
    ModelDataset, ModelMetadata, StructuredGrid, TimeAxis, TimePoint, TimeUnit)
from pump_viewer.ui.model import load_baseline, compute_bundle
from pump_viewer.analysis import BaselineMapping

@pytest.fixture
def pump():
    g=StructuredGrid(1,2,3,np.full(3,10.),np.full(2,10.),
        np.full((2,3),10.),np.zeros((1,2,3)))
    axis=TimeAxis((TimePoint(0,0,1.,1.,0),),TimeUnit.DAYS)
    return ModelDataset(g,GridTransform(g),BoundaryConditions(np.array([[[1,0,1],[1,1,-1]]])),
        ArrayHeadSource(np.full((1,1,2,3),5.),axis),
        ModelMetadata('test','synthetic','m',TimeUnit.DAYS,hdry=-1e30,hnoflo=-999.99))

def test_reject_missing_natural_heads(tmp_path,pump):
    path=tmp_path/'baseline.npz'
    np.savez(path,strt=np.ones(pump.grid.shape))
    with pytest.raises(ValueError,match='natural_heads'):
        load_baseline(pump,path)

def test_reject_wrong_shape(tmp_path,pump):
    path=tmp_path/'baseline.npz'
    np.savez(path,natural_heads=np.ones((2,3)))
    with pytest.raises(ValueError,match='expected one numeric'):
        load_baseline(pump,path)

def test_explicit_baseline_masks_and_totim(tmp_path,pump):
    path=tmp_path/'baseline.npz'
    np.savez(path,natural_heads=np.full(pump.grid.shape,8.))
    baseline=load_baseline(pump,path)
    try:
        frame=compute_bundle(pump,baseline,BaselineMapping(steady_baseline_index=0),0,4,9)
        assert (frame.generation,frame.request_id,frame.totim)==(4,9,1.)
        assert frame.drawdown[0,0,0]==3
        assert frame.drawdown.mask[0,0,1]
        assert not frame.drawdown.mask[0,1,2]  # constant-head remains valid
    finally: baseline.close()
