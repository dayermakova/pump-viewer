import csv
import importlib.util
import json
from pathlib import Path
from types import SimpleNamespace
import numpy as np
import pytest
from pump_viewer.io.modpath import reader,analysis as m
from pump_viewer.modpath_cli import main

@pytest.fixture
def demo(tmp_path):
    script=Path(__file__).resolve().parents[3]/'scripts/generate_mf6_modpath_demo.py'
    spec=importlib.util.spec_from_file_location('mpdemo',script); module=importlib.util.module_from_spec(spec); spec.loader.exec_module(module)
    return module.synthetic(tmp_path/'demo')


def load(demo,**kwargs):
    return m.load(pathline=demo/'demo.mppth',endpoint=demo/'demo.mpend',timeseries=demo/'demo.timeseries',**kwargs)


def test_pathlines(demo):
    p=reader.pathlines(demo/'demo.mppth'); assert len(p)==3; assert p[2,1][2].time==30; assert p[1,2][1].node==2


def test_endpoints(demo):
    direction,e=reader.endpoints(demo/'demo.mpend'); assert direction=='forward'; assert e[1,2].duration==20; assert e[1,2].end.node==4


def test_timeseries(demo):
    p=reader.timeseries(demo/'demo.timeseries'); assert p==reader.pathlines(demo/'demo.mppth')


def test_group_filter(demo):
    d=load(demo,groups=[2]); assert d['keys']==[(2,1)]


def test_well_filter_and_stats(demo):
    d=load(demo,well_node=4); r=m.report(d,[5,10,20],'days'); assert r['particles']==2 and r['points']==6; assert r['travel_time']==dict(min=10,max=20,mean=15); assert r['isochrone_counts']=={'5.0':2,'10.0':2,'20.0':1}; assert r['sampled_capture_cells']==[dict(node=1,particles=2,min_time=10,max_time=20,mean_time=15)]


def test_forward_isochrones(demo):
    d=load(demo,well_node=4); marks=m.markers(d,[0,5,20,21]); assert len(marks)==5; assert marks[0]['x']==35; assert marks[1]['x']==15; assert marks[-1]['x']==5


def test_backward_isochrones(demo):
    p=demo/'demo.mpend'; p.write_text(p.read_text().replace('1 3 3 3 0.0','2 3 3 3 0.0')); d=load(demo,well_node=1); assert d['direction']=='backward'; assert len(d['keys'])==3; assert m.markers(d,[0])[0]['x']==5


def test_timeseries_source(demo):
    d=load(demo,source='timeseries',groups=[1]); assert len(d['tracks'])==2


def test_endpoint_only(demo):
    d=m.load(endpoint=demo/'demo.mpend'); assert m.report(d,[],'days')['tracks']==0


@pytest.mark.parametrize('kwargs',[{'groups':[99]},{'direction':'backward'},{'statuses':[99]}])
def test_invalid_selection(demo,kwargs):
    with pytest.raises(ValueError): load(demo,**kwargs)


def test_truncated(demo):
    p=demo/'demo.mppth'; p.write_text('\n'.join(p.read_text().splitlines()[:-1]));
    with pytest.raises(ValueError,match='Truncated'): reader.pathlines(p)


def test_missing_header(demo):
    p=demo/'demo.timeseries'; p.write_text('MODPATH_TIMESERIES_FILE 7\n');
    with pytest.raises(ValueError,match='HEADER'): reader.timeseries(p)


def test_transform():
    grid=SimpleNamespace(get_coords=lambda x,y:(100-y,200+x)); a=m.transform_xy([[2,3,4]],grid,'local'); np.testing.assert_array_equal(a,[[97,202,4]]); np.testing.assert_array_equal(m.transform_xy([[2,3,4]],grid,'world'),[[2,3,4]])


def test_export_cli(demo,tmp_path):
    out=tmp_path/'out'; assert main(['--pathline',str(demo/'demo.mppth'),'--endpoint',str(demo/'demo.mpend'),'--well-node','4','--isochrones','5','10','20','--export',str(out)])==0
    assert len(list(out.glob('*.png')))==2; assert all(p.read_bytes().startswith(b'\x89PNG') for p in out.glob('*.png')); assert len(list(out.glob('*.csv')))==4; assert json.loads((out/'modpath.json').read_text())['particles']==2
    with (out/'isochrones.csv').open() as f: assert len(list(csv.DictReader(f)))==5


def test_bad_level(demo):
    with pytest.raises(ValueError): m.markers(load(demo),[-1])


def test_overlay_render(demo):
    grid=SimpleNamespace(grid_lines=[[(0,0),(40,0)],[(40,0),(40,1)]],get_coords=lambda x,y:(x,y),grid_type='structured'); fig=m.figure(load(demo),[5],'days',grid=grid); assert fig.axes[0].collections


def test_flopy_fixture_agreement(demo):
    flopy=pytest.importorskip('flopy'); a=flopy.utils.PathlineFile(demo/'demo.mppth'); b=flopy.utils.EndpointFile(demo/'demo.mpend'); c=flopy.utils.TimeseriesFile(demo/'demo.timeseries'); assert len(a._data)==9 and len(b._data)==3 and len(c._data)==9
    assert sorted(b._data['time']-b._data['time0'])==[10,20,30]
