import importlib.util
import json
from pathlib import Path
from types import SimpleNamespace
import os
import shutil
import numpy as np
import pytest
from pump_viewer.io.diagnostics.engine import classify,horizontal_edges,gradients,solver_diagnostics,evaluate,figure
from pump_viewer.diagnose_cli import main

ROOT=Path(__file__).resolve().parents[3]

def module(path):
    spec=importlib.util.spec_from_file_location('mvp15_fixture',ROOT/path); m=importlib.util.module_from_spec(spec); spec.loader.exec_module(m); return m

@pytest.fixture
def pmwin(tmp_path):
    return module('build/make_ci_fixture.py').make_fixture(tmp_path/'fixture')[0]


def test_exact_markers_and_transition():
    h=np.array([[-1e30,1e30,-999.99,12.,-2.,5.,np.nan,8.]])
    a=np.ones_like(h,bool); a[0,7]=False
    h=np.ma.array(h,mask=[[0,0,0,0,0,0,0,0]])
    _,v,f=classify(h,a,np.full(h.shape,10.),np.zeros(h.shape),-1e30,1e30,np.ones_like(a))
    assert f['dry'].sum()==f['newly_dry'].sum()==f['noflow'].sum()==f['above_top'].sum()==f['nonfinite'].sum()==1
    assert f['below_bottom'].sum()==2 and v.sum()==4


def test_unknown_marker_and_mask():
    h=np.ma.array([1.,-999.99,5.],mask=[True,False,False]); a=np.ones(3,bool)
    _,v,f=classify(h,a,np.full(3,10.),np.zeros(3),None,-999.99)
    assert f['missing'].sum()==1 and f['noflow'].sum()==1 and not f['dry'].any() and v.sum()==1


def test_structured_gradients():
    g=SimpleNamespace(shape=(1,2,3),delr=np.array([10.,20.,30.]),delc=np.array([5.,15.]))
    h=np.array([[[0.,15.,40.],[10.,25.,50.]]]); v=np.ones_like(h,bool)
    q,n=gradients(h,v,horizontal_edges(g)); assert n==7; np.testing.assert_allclose(q,1.)
    v[0,0,1]=False; q,n=gradients(h,v,horizontal_edges(g)); assert n==4 and np.isnan(q[0,0,1])


def test_disv_edges_exclude_vertical():
    g=SimpleNamespace(shape=(2,2),centers=np.array([[0.,0.],[2.,0.]])); b=SimpleNamespace(ia=np.array([0,3,6,9,12]),ja=np.array([0,1,2,1,0,3,2,0,3,3,1,2]))
    edges=horizontal_edges(g,b); q,n=gradients(np.array([[0.,4.],[10.,12.]]),np.ones((2,2),bool),edges)
    assert n==2; np.testing.assert_allclose(q,[[2,2],[1,1]])


def test_solver_diagnostics(tmp_path):
    p=tmp_path/'model.lst'; p.write_text('TIME STEP 2 IN STRESS PERIOD 1\nFAILED TO CONVERGE\nNO CONVERGENCE FAILURE\n')
    c=tmp_path/'ims.outer.csv'; c.write_text('totim,kper,kstp,nouter,solution_outer_dvmax\n1,1,1,1,1\n1,1,1,2,0.00001\n2,1,2,1,0.02\n')
    r=solver_diagnostics([p],[c],.001); assert len(r['findings'])==2 and len(r['steps'])==2
    assert r['findings'][0]['kstp']==2 and r['findings'][1]['code']=='outer_dvmax_screen'


def test_no_solver_evidence():
    r=solver_diagnostics([],[],.001); assert not r['findings'] and r['warnings']


def test_pmwin_full(pmwin):
    m,*_=evaluate(pmwin,pmwin=True,time=12,gradient=.1)
    assert m['shape']==[2,2,3] and m['active']==11 and m['inactive']==1 and m['valid']==11
    assert m['markers']['hdry'] is None and m['counts']['dry']==0 and m['counts']['above_top']==0
    assert len(m['budget_steps'])==2 and all(r['percent_discrepancy']==0 for r in m['budget_steps'])
    assert any('HDRY unknown' in n for n in m['notes'])
    (pmwin/'pump_viewer_georef.json').write_text(json.dumps(dict(xoff=1000,yoff=2000,angrot=30,epsg=3763)))
    shifted,*_=evaluate(pmwin,pmwin=True,time=12,gradient=.1)
    assert shifted['origin']==[1000,2000,30] and shifted['crs']=='EPSG:3763'
    assert shifted['counts']==m['counts']


def test_cli_json_and_map(pmwin,tmp_path):
    from pump_viewer.cli import main as cli
    p=tmp_path/'diagnostics.json'; f=tmp_path/'map.png'
    assert cli(['diagnose','--pmwin',str(pmwin),'--output',str(p),'--map',str(f)])==0
    assert json.loads(p.read_text())['totim']==12 and f.read_bytes().startswith(b'\x89PNG')
    assert main(['--pmwin',str(pmwin),'--totim','999'])==2


def test_multilayer_runner_compare():
    script=module('scripts/check_mvp14_run.py'); times=[1.,2.,3.]; arrays=[np.full((2,1,2),t) for t in times]
    ds=SimpleNamespace(heads=SimpleNamespace(time_axis=SimpleNamespace(points=[SimpleNamespace(totim=t) for t in times],__len__=lambda:3)),get_heads=lambda i:arrays[i])
    class Axis(list):
        @property
        def points(self): return self
    ds.heads.time_axis=Axis(SimpleNamespace(totim=t) for t in times)
    class Head:
        def get_times(self): return times
        def get_data(self,*,totim): return arrays[times.index(totim)]
    script.compare_saved_heads(ds,Head(),expected=3)


@pytest.mark.parametrize('disv',[False,True])
def test_real_analytic(tmp_path,disv):
    pytest.importorskip('flopy'); exe=shutil.which(os.environ.get('PV_MF6_EXE') or 'mf6')
    if not exe: pytest.skip('mf6 executable not available')
    p=module('scripts/generate_mf6_gis_demo.py').generate(tmp_path/'model',exe,disv=disv)
    m,*_=evaluate(p/'mfsim.nam',disv=disv,time=1,gradient=.09)
    assert m['valid']==8 and m['counts']['high_gradient']==8 and m['gradient_edges']==10
    assert m['counts']['dry']==m['counts']['above_top']==m['counts']['below_bottom']==0
    assert len(m['budget_steps'])==1 and abs(m['budget_steps'][0]['percent_discrepancy'])<1e-5


def test_pmwin_budget_warning(pmwin):
    p=pmwin/'output.dat'; p.write_text(p.read_text().replace('PERCENT DISCREPANCY = 0.00     PERCENT DISCREPANCY = 0.00','PERCENT DISCREPANCY = 0.00     PERCENT DISCREPANCY = -2.50',1))
    m,*_=evaluate(pmwin,pmwin=True,discrepancy=1.)
    assert [r['flagged'] for r in m['budget_steps']]==[True,False]
    assert m['budget_steps'][0]['percent_discrepancy']==-2.5 and m['budget_steps'][0]['source']=='listing'


def test_missing_budget_and_explicit_marker(pmwin):
    (pmwin/'output.dat').unlink(); (pmwin/'budget.dat').unlink()
    m,*_=evaluate(pmwin,pmwin=True,hdry_override=91.)
    assert m['counts']['dry']==1 and m['valid']==10 and m['markers']['hdry_source']=='explicit override'
    assert not m['budget_steps'] and m['budget_warnings']
