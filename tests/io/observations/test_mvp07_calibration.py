import csv
import json
import os
from pathlib import Path
import numpy as np
import pytest
from pump_viewer.core import (StructuredGrid, GridTransform, BoundaryConditions, ModelDataset, ModelMetadata, ArrayHeadSource, TimeAxis, TimePoint, TimeUnit)
from pump_viewer.io.observations.calibration import Observation,evaluate,metrics,read_csv,read_obs,export


def dataset():
    g=StructuredGrid(1,2,2,[10.,20.],[30.,40.],np.full((2,2),10.),np.zeros((1,2,2)))
    axis=TimeAxis((TimePoint(0,0,1.,1.,0),TimePoint(1,0,2.,2.,1)),TimeUnit.DAYS)
    return ModelDataset(g,GridTransform(g),BoundaryConditions(np.array([[[1,1],[0,1]]])),ArrayHeadSource(np.array([[[[2.,4.],[8.,-1e30]]],[[[3.,5.],[8.,-1e30]]]]),axis),ModelMetadata(name='test',source_format='mf6',length_unit='m',time_unit=TimeUnit.DAYS,hdry=-1e30,hnoflo=1e30))


def measurements():
    return [Observation('a',1,1,1,1.,1.),Observation('b',1,1,2,1.,6.),Observation('a',1,1,1,2.,2.)]


def test_metrics():
    r=evaluate(dataset(),measurements()); s=r.metadata['statistics']; assert s['n']==3
    assert s['me']==0.; assert s['mae']==pytest.approx(4/3); assert s['rmse']==pytest.approx(np.sqrt(2)); assert s['nrmse']==pytest.approx(100*np.sqrt(2)/5)


def test_invalid_cells_and_unsaved_time():
    r=evaluate(dataset(),[Observation('dry',1,2,2,1.,4.),Observation('inactive',1,2,1,1.,4.),Observation('time',1,1,1,1.5,4.)]); assert [x['status'] for x in r.rows]==['invalid_cell','invalid_cell','unsaved_time']; assert r.metadata['statistics']['rmse'] is None


@pytest.mark.parametrize('bad',[Observation('a',1,1,1,1.,2.),Observation('a',1,1,2,2.,2.),Observation('x',2,1,1,1.,2.),Observation('x',1,1,1,1.,float('nan'))])
def test_bad_observations(bad):
    with pytest.raises(ValueError): evaluate(dataset(),measurements()+[bad])


def test_obs_output(tmp_path):
    p=tmp_path/'obs.csv'; p.write_text('time,A,B\n1,2,4\n2,3,5\n'); r=evaluate(dataset(),measurements(),read_obs(p)); assert r.metadata['statistics']['n']==3
    p.write_text('time,A,B\n1,9,4\n2,3,5\n');
    with pytest.raises(ValueError,match='does not match'): evaluate(dataset(),measurements(),read_obs(p))


def test_missing_obs_output():
    r=evaluate(dataset(),measurements(),{1.:{'a':2.}}); assert r.metadata['statistics']['n']==1; assert r.metadata['excluded']==2; assert r.metadata['statistics']['nrmse'] is None


def test_export(tmp_path):
    r=evaluate(dataset(),measurements()); export(r,tmp_path,time=1,site='a')
    for kind in ('scatter','map','timeseries'): assert (tmp_path/f'{kind}.png').read_bytes().startswith(b'\x89PNG')
    assert json.loads((tmp_path/'calibration.json').read_text())['statistics']['n']==3
    assert len(list(csv.DictReader((tmp_path/'pairs.csv').open())))==3


def test_cli(tmp_path,monkeypatch):
    from pump_viewer.cli import main
    from pump_viewer.io.observations import calibration as mod
    monkeypatch.setattr(mod,'calibrate',lambda *a,**k:evaluate(dataset(),measurements()))
    assert main(['calibrate','--modflow','x','--observations','y','--totim','1','--export',str(tmp_path)])==0
    assert (tmp_path/'scatter.png').exists()


def test_real_demos(tmp_path,monkeypatch):
    pytest.importorskip('flopy',minversion='3.12.0'); exe=os.environ.get('PV_MF6_EXE')
    if not exe: pytest.skip('set PV_MF6_EXE')
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[3]/'scripts'))
    from generate_mf6_calibration_demos import generate
    from pump_viewer.io.observations.calibration import calibrate
    generate(tmp_path,exe)
    for case,n in [('twri',4),('transient',44)]:
        d=tmp_path/case; r=calibrate(d/'mfsim.nam',d/'measurements.csv',obs=d/f'{case}.obs.csv'); s=r.metadata['statistics']
        assert s['n']==n and r.metadata['excluded']==0; assert s['rmse']==pytest.approx(np.sqrt(.05),abs=1e-8); assert s['mae']==pytest.approx(.2,abs=1e-8); assert s['me']==pytest.approx(0,abs=1e-8)
