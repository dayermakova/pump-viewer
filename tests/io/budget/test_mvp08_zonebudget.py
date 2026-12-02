import csv
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import numpy as np
import pytest
from pump_viewer.io.budget.zonebudget import (aggregate,mf6_edges,external_entries,load_zones,zones_array,choose_step,calculate,export,classic_edges)


def example():
    z=np.array([[[1,1,2,2]]]); active=np.ones_like(z,bool)
    a,b,q=np.array([0,1,2]),np.array([1,2,3]),np.array([1.,1.,1.])
    return aggregate(z,active,[(a,b,q)],[('CHD',np.array([0,3]),np.array([1.,-1.]))])


def test_analytic():
    r=example(); assert r['transfers']==[dict(from_zone=1,to_zone=2,rate=1.)]
    assert all(t['inflow']==t['outflow']==1 and t['net']==0 for t in r['totals'])


def test_ja_sign_diagonal():
    a,b,q=mf6_edges([0,2,4],[0,1,1,0],[999,-3,-999,3],2)
    assert a.tolist()==[0] and b.tolist()==[1] and q.tolist()==[3.]


def test_ja_asymmetric():
    with pytest.raises(ValueError,match='reciprocal'): mf6_edges([0,2,4],[0,1,1,0],[0,-3,0,2],2)


def test_ja_missing():
    with pytest.raises(ValueError,match='reciprocal'): mf6_edges([0,2,3],[0,1,1],[0,-3,0],2)


def test_pass_through():
    a,b,q=mf6_edges([0,2,3,5],[0,2,1,2,0],[0,-2,0,0,2],3)
    r=aggregate(np.array([1,0,2]),np.array([1,0,1]),[(a,b,q)],[])
    assert r['transfers'][0]['rate']==2


def test_zone_zero_and_reverse():
    r=aggregate(np.array([1,0,2]),np.ones(3,bool),[(np.array([0,1]),np.array([1,2]),np.array([-2.,4.]))],[])
    assert r['transfers']==[dict(from_zone=0,to_zone=1,rate=2.),dict(from_zone=0,to_zone=2,rate=4.)]


def test_opposite_list_flows():
    data=np.array([(1,7.),(1,-4.)],dtype=[('node','i4'),('q','f8')]); n,q=external_entries(data,(1,1,1))
    r=aggregate(np.ones(1,int),np.ones(1,bool),[],[('WEL',n,q)])
    assert r['totals'][0]['inflow']==7 and r['totals'][0]['outflow']==4


def test_inactive_rejected():
    with pytest.raises(ValueError,match='Inactive'): aggregate(np.array([1]),np.array([False]),[],[])


def test_csv_npy(tmp_path):
    p=tmp_path/'zones.csv'; p.write_text('layer,row,column,zone\n1,1,1,2\n1,1,2,0\n'); a=load_zones(p,(1,1,2)); assert a.tolist()==[[[2,0]]]
    np.save(tmp_path/'zones.npy',a); np.testing.assert_array_equal(load_zones(tmp_path/'zones.npy',a.shape),a)
    p.write_text('layer,row,column,zone\n1,1,1,2\n1,1,1,3\n');
    with pytest.raises(ValueError): load_zones(p,(1,1,2))


def test_noninteger():
    with pytest.raises(ValueError): zones_array(np.array([[[1.]]]),(1,1,1))


def test_classic_face():
    class Source:
        def get_terms(self,index): return ['FLOW RIGHT FACE']
        def read_term(self,index,name): return np.array([[[2.,0.]]])
    z=np.array([[[1,2]]]); active=np.ones_like(z,bool)
    r=aggregate(z,active,classic_edges(Source(),0,z,active),[])
    assert r['transfers']==[dict(from_zone=1,to_zone=2,rate=2.)]


def test_step():
    class Source:
        keys=((0,0),(1,0))
        def totim(self,i): return i+1.
    assert choose_step(Source(),2)==1
    with pytest.raises(ValueError): choose_step(Source(),None)
    with pytest.raises(ValueError): choose_step(Source(),1.5)


def test_exports(tmp_path):
    r=example(); r['totim']=1.; export(r,tmp_path)
    assert (tmp_path/'zonebudget.png').read_bytes().startswith(b'\x89PNG')
    assert json.loads((tmp_path/'zonebudget.json').read_text())==r
    assert len(list(csv.DictReader((tmp_path/'components.csv').open())))==4


def test_real_solver(tmp_path):
    pytest.importorskip('flopy'); exe=os.environ.get('PV_MF6_EXE') or shutil.which('mf6')
    if not exe: pytest.skip('mf6 unavailable')
    script=Path(__file__).resolve().parents[3]/'scripts/generate_mf6_zonebudget_demo.py'
    d=tmp_path/'model'; subprocess.run([sys.executable,str(script),'--output',str(d),'--mf6',exe],check=True)
    a=calculate(d/'mfsim.nam',d/'zones.npy',totim=1); b=calculate(d/'mfsim.nam',d/'zones.csv',totim=1)
    assert a==b
    assert len(a['transfers'])==1 and a['transfers'][0]['from_zone']==1 and a['transfers'][0]['to_zone']==2
    assert a['transfers'][0]['rate']==pytest.approx(1,abs=1e-7)
    for t in a['totals']:
        assert t['inflow']==pytest.approx(1,abs=1e-7) and t['outflow']==pytest.approx(1,abs=1e-7)


def test_pmwin_fixture(tmp_path):
    import importlib.util
    from pump_viewer.io.pmwin import PmwinAdapter
    root=Path(__file__).resolve().parents[3]
    spec=importlib.util.spec_from_file_location('make_zone_fixture',root/'build/make_ci_fixture.py')
    module=importlib.util.module_from_spec(spec); spec.loader.exec_module(module)
    project=module.make_fixture(tmp_path)[0]; ds=PmwinAdapter(project).load()
    try: zones=np.where(ds.boundaries.ibound!=0,np.array([1,2])[:,None,None],0)
    finally: ds.close()
    r=calculate(project,zones,pmwin=True,totim=12)
    assert r['transfers']==[dict(from_zone=1,to_zone=2,rate=4.)]
    assert [(t['inflow'],t['outflow']) for t in r['totals']]==[(10.,10.),(4.,4.)]


def test_missing_classic_face():
    class Source:
        def get_terms(self,index): return []
    z=np.array([[[1,2]]]); active=np.ones_like(z,bool)
    with pytest.raises(ValueError,match='Missing FLOW RIGHT FACE'): list(classic_edges(Source(),0,z,active))


def test_real_transient_external_terms(tmp_path):
    pytest.importorskip('flopy'); exe=os.environ.get('PV_MF6_EXE') or shutil.which('mf6')
    if not exe: pytest.skip('mf6 unavailable')
    import importlib.util
    from pump_viewer.io.modflow.mf6_adapter import MF6Adapter
    from pump_viewer.io.budget.service import BudgetProject
    root=Path(__file__).resolve().parents[3]
    spec=importlib.util.spec_from_file_location('build_zone_transient',root/'scripts/generate_mf6_demos.py')
    module=importlib.util.module_from_spec(spec); spec.loader.exec_module(module)
    d=tmp_path/'transient'; sim=module.build_case(d,'transient',exe)
    ok,lines=sim.run_simulation(silent=True,report=True); assert ok,'\n'.join(lines)
    ds=MF6Adapter(d/'mfsim.nam').load(); bp=None
    try:
        zones=np.where(ds.boundaries.ibound!=0, np.where(np.arange(ds.grid.ncol)<6,1,2),0)
        bp=BudgetProject.from_dataset(ds); expected=bp.record((9,1)).rates
        r=calculate(d/'mfsim.nam',zones,totim=11)
        for term in expected:
            rows=[row for row in r['components'] if row['component']==term.name]
            assert sum(row['inflow'] for row in rows)==pytest.approx(term.inflow,abs=1e-7)
            assert sum(row['outflow'] for row in rows)==pytest.approx(term.outflow,abs=1e-7)
        assert len(r['totals'])==2 and all(abs(t['net'])<1e-5 for t in r['totals'])
    finally:
        if bp is not None and bp.cbc is not None: bp.cbc.close()
        ds.close()
