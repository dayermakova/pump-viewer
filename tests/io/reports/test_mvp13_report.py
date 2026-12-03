import builtins
import importlib.util
import json
from pathlib import Path
import shutil
import os
import subprocess
import sys
import numpy as np
import pytest
from pump_viewer.io.gis.source import crs_text,package_crs
from pump_viewer.io.gis.formats import read_overlay
from pump_viewer.report_cli import parser,main
from pump_viewer.io.reports.engine import generate
from types import SimpleNamespace

ROOT=Path(__file__).resolve().parents[3]


def test_flopy_structured_crs():
    arr=np.rec.array([('crs','EPSG:3763')],dtype=[('crs_0','O'),('crs_1','O')])
    assert crs_text(arr)==crs_text(arr[0])=='EPSG:3763'
    assert package_crs(SimpleNamespace(crs=SimpleNamespace(get_data=lambda:arr)))=='EPSG:3763'
    assert crs_text(('CRS','epsg: 3763'))=='EPSG:3763'
    assert crs_text((b'crs',b'EPSG:3763'))=='EPSG:3763'
    assert crs_text(arr[:0]) is None and crs_text(('crs',None)) is None
    with pytest.raises(ValueError): crs_text(np.rec.array([('crs','EPSG:3763'),('crs','EPSG:4326')],dtype=arr.dtype))
    with pytest.raises(ValueError): crs_text(('bad','EPSG:3763'))


def test_native_overlay_without_pyproj(tmp_path,monkeypatch):
    orig=builtins.__import__
    def intercept(name,*a,**kw):
        if name=='pyproj': raise ImportError('test missing pyproj')
        return orig(name,*a,**kw)
    monkeypatch.setattr(builtins,'__import__',intercept)
    p=tmp_path/'points.geojson'; p.write_text(json.dumps(dict(type='FeatureCollection',pv_crs='epsg: 3763',features=[dict(type='Feature',geometry=dict(type='Point',coordinates=[1000,2000]),properties={})])))
    crs=crs_text(np.rec.array([('crs','EPSG:3763')],dtype=[('a','O'),('b','O')]))
    assert read_overlay(p,crs)[0]['geometry']['coordinates']==[1000.,2000.]
    with pytest.raises(ValueError,match='pyproj missing'): read_overlay(p,'EPSG:3857')


@pytest.fixture
def pmwin(tmp_path):
    spec=importlib.util.spec_from_file_location('fixture',ROOT/'build/make_ci_fixture.py'); mod=importlib.util.module_from_spec(spec); spec.loader.exec_module(mod)
    project,baseline=mod.make_fixture(tmp_path/'fixture')
    zones=np.ones((2,2,3),dtype=np.int32); zones[0,1,1]=0; zones[1]=2
    z=tmp_path/'zones.npy'; np.save(z,zones)
    obs=tmp_path/'measurements.csv'; obs.write_text('id,layer,row,column,totim,observed\na,1,1,1,12,90.9\nb,1,1,2,12,90.1\nc,1,1,3,12,88.7\nd,1,2,1,12,88.3\n')
    return project,baseline,z,obs


def test_full_pmwin_pdf(pmwin,tmp_path):
    p,b,z,o=pmwin; out=tmp_path/'complete.pdf'
    a=parser().parse_args(['--pmwin',str(p),'--baseline',str(b),'--zones',str(z),'--observations',str(o),'--totim','12','--output',str(out)])
    r=generate(a)
    assert out.read_bytes().startswith(b'%PDF-') and r['pages']>=12
    assert json.loads(out.with_suffix('.json').read_text())==r
    assert r['drawdown']['minimum']==r['drawdown']['maximum']==3.
    assert r['budget']['totals']['inflow']==r['budget']['totals']['outflow']==10.
    assert r['zonebudget']['transfers']==[dict(from_zone=1,to_zone=2,rate=4.)]
    assert r['calibration']['statistics']['rmse']==pytest.approx(np.sqrt(.05))
    assert r['calibration']['statistics']['n']==4 and not r['omitted']
    assert len(r['head_series']['mean'])==1
    assert r['head_series']['mean']==[88.8]


def test_report_missing_optional(pmwin,tmp_path):
    p,*_=pmwin; out=tmp_path/'basic.pdf'
    assert main(['--pmwin',str(p),'--output',str(out)])==0
    r=json.loads(out.with_suffix('.json').read_text()); assert set(r['omitted'])=={'drawdown','zonebudget','calibration'}
    assert r['pages']==9 and r['totim']==12 and 'diagnostics' in r['sections']


def test_report_invalid_request_no_partial_files(pmwin,tmp_path):
    p,*_=pmwin; out=tmp_path/'bad.pdf'
    assert main(['--pmwin',str(p),'--totim','999','--output',str(out)])==2
    assert not out.exists() and not out.with_suffix('.json').exists()
    assert main(['--pmwin',str(p),'--section-row','99','--output',str(out)])==2
    assert not out.exists() and not out.with_suffix('.json').exists()
    assert not list(tmp_path.glob('.pv-report-*'))


def test_report_refuses_overwrite(pmwin,tmp_path):
    p,*_=pmwin; out=tmp_path/'existing.pdf'; out.write_bytes(b'old')
    assert main(['--pmwin',str(p),'--output',str(out)])==2
    assert out.read_bytes()==b'old'


def test_cli_dispatch(pmwin,tmp_path):
    from pump_viewer.cli import main as cli
    p,*_=pmwin; out=tmp_path/'dispatch.pdf'
    assert cli(['report','--pmwin',str(p),'--output',str(out)])==0
    assert out.is_file()


@pytest.fixture(scope='module')
def real(tmp_path_factory):
    pytest.importorskip('flopy'); exe=shutil.which(os.environ.get('PV_MF6_EXE','mf6'))
    if not exe: pytest.skip('mf6 executable unavailable')
    d=tmp_path_factory.mktemp('report_models')
    subprocess.run([sys.executable,str(ROOT/'scripts/generate_mf6_calibration_demos.py'),'--output',str(d/'models'),'--mf6',exe],check=True)
    subprocess.run([sys.executable,str(ROOT/'scripts/generate_mf6_gis_demo.py'),'--output',str(d/'gis'),'--mf6',exe],check=True)
    return d


def test_real_transient_report(real,tmp_path):
    import flopy
    p=real/'models/transient'; h=flopy.utils.HeadFile(str(p/'transient.hds'),precision='double')
    try: base=h.get_data(kstpkper=(0,0)); np.savez(tmp_path/'baseline.npz',natural_heads=base)
    finally: h.close()
    z=np.ones(base.shape,dtype=np.int32); z[1]=2; z[:,0,5]=0; np.save(tmp_path/'zones.npy',z)
    r=generate(parser().parse_args(['--modflow',str(p/'mfsim.nam'),'--baseline',str(tmp_path/'baseline.npz'),'--zones',str(tmp_path/'zones.npy'),'--observations',str(p/'measurements.csv'),'--obs-output',str(p/'transient.obs.csv'),'--totim','11','--output',str(tmp_path/'transient.pdf')]))
    assert r['calibration']['statistics']['n']==44 and r['calibration']['statistics']['rmse']==pytest.approx(np.sqrt(.05),abs=1e-8)
    assert len(r['head_series']['totim'])==11 and not r['omitted']
    assert all(abs(t['percent_discrepancy'])<1e-5 for t in r['zonebudget']['totals'])


def test_real_disv_report(real,tmp_path):
    p=real/'gis/disv'; z=np.array([[1,1,2,2,1,1,2,2]],dtype=np.int32); np.save(tmp_path/'zones.npy',z)
    r=generate(parser().parse_args(['--modflow',str(p/'mfsim.nam'),'--disv','--zones',str(tmp_path/'zones.npy'),'--overlay',str(p/'background.geojson'),'--step','1','--output',str(tmp_path/'disv.pdf')]))
    assert r['head']['crs']=='EPSG:3763' and r['head']['levels']==[6.,7.]
    assert r['head']['minimum']==pytest.approx(5) and r['head']['maximum']==pytest.approx(8)
    assert 'zone_transfers' in r['sections'] and len(r['section_line'])==4
