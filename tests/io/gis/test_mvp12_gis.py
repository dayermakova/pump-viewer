"""Numerical contour, GIS georeferencing, optional formats and real classic IO."""
import importlib.util
import json
import os
from pathlib import Path
import shutil
from types import SimpleNamespace
import numpy as np
import pytest
from pump_viewer.core import StructuredGrid, GridTransform
from pump_viewer.io.gis.contours import MapData, structured_polygons, transform_xy, line_features, levels_for, grid_features, figure
from pump_viewer.io.gis.formats import geojson, read_overlay, shapefile, geotiff, transform_geometry
from pump_viewer.io.gis.source import load_map, settings, package_crs
from pump_viewer.benchmark_pmwin import compare_readers
from pump_viewer.benchmark_cli import write_fixture


def demo(mask=None,rotation=0,crs=None):
    g=StructuredGrid(1,2,4,[10]*4,[10]*2,np.full((2,4),10.),np.zeros((1,2,4)))
    t=GridTransform(g,1000.,2000.,rotation,crs)
    p,c,i=structured_polygons(g,t)
    return MapData(p,c,np.ma.array([8.,7.,6.,5.]*2,mask=False if mask is None else mask),i,dict(layer=1,quantity='head',totim=1.,units='m',crs=crs))


def assert_lines(lines,rotation=0):
    assert len(lines)==2
    for f in lines:
        xy=np.asarray(f['geometry']['coordinates']); local=transform_xy(xy- [1000,2000],0,0,-rotation)
        level=f['properties']['level']; np.testing.assert_allclose(local[:,0],85-10*level,atol=1e-7)
        assert np.linalg.norm(np.diff(local,axis=0),axis=1).sum()==pytest.approx(20.,abs=1e-7)


@pytest.mark.parametrize('angle',[0.,30.,90.])
def test_analytic_rotated_contours(angle):
    d=demo(rotation=angle); lines,levels=line_features(d,step=1)
    assert levels==[6.,7.]; assert_lines(lines,angle)


def test_explicit_and_auto_levels():
    d=demo(); f,l=line_features(d,levels=[5,6.5,8]); assert l==[6.5] and len(f)==1
    assert len(levels_for(d.values))>0
    assert levels_for(np.array([1.,1.])).size==0
    assert line_features(MapData(d.polygons,d.centers,np.ma.ones(8),d.ids,d.metadata))==([],[])


@pytest.mark.parametrize('step',[0.,-1.,float('nan'),.001])
def test_bad_step(step):
    with pytest.raises(ValueError): levels_for(demo().values,step)


def test_mask_no_bridge():
    d=demo(mask=[0,0,1,1,0,0,1,1]); lines,levels=line_features(d,levels=[7.5]); assert levels==[7.5]
    assert lines and all(np.max(np.asarray(f['geometry']['coordinates'])[:,0])<=1020 for f in lines)
    assert sum(not f['properties']['valid'] for f in grid_features(d))==4


def test_one_cell_no_fake_contour():
    d=demo(mask=[0,1,1,1,1,1,1,1]); assert line_features(d)==([],[])


def test_georef_settings(tmp_path):
    p=tmp_path/'geo.json'; p.write_text(json.dumps(dict(xoff=1000,yoff=2000,angrot=30,epsg=3763)))
    assert settings(p)==((1000.,2000.,30.),'EPSG:3763')
    p.write_text('{"epsg":3763}')
    with pytest.raises(ValueError): settings(p)


def test_crs_mfdata_not_class_template():
    d=SimpleNamespace(crs=object(),_crs=SimpleNamespace(get_data=lambda:'3763'))
    assert package_crs(d)=='EPSG:3763'


def test_geojson_local_overlay(tmp_path):
    d=demo(); p=tmp_path/'local.geojson'; fs=list(grid_features(d)); geojson(p,fs,None)
    doc=json.loads(p.read_text()); assert doc['pv_coordinate_space']=='local' and 'crs' not in doc
    with pytest.raises(ValueError): read_overlay(p,None)
    assert len(read_overlay(p,None,native=True))==8


def test_native_geojson_preserves_projection(tmp_path):
    d=demo(crs='EPSG:3763'); p=tmp_path/'grid.geojson'; geojson(p,grid_features(d),d.metadata['crs']); fs=read_overlay(p,'EPSG:3763'); assert len(fs)==8
    assert fs[0]['geometry']['coordinates'][0][0]==[1000.,2010.]


def test_wgs84_roundtrip(tmp_path):
    pytest.importorskip('pyproj'); d=demo(crs='EPSG:3763'); p=tmp_path/'wgs84.geojson'; geojson(p,grid_features(d),d.metadata['crs'],wgs84=True)
    assert json.loads(p.read_text())['pv_crs']=='OGC:CRS84'
    fs=read_overlay(p,'EPSG:3763'); np.testing.assert_allclose(fs[0]['geometry']['coordinates'][0],list(grid_features(d))[0]['geometry']['coordinates'][0],atol=1e-6)


def test_shapefile_roundtrip(tmp_path):
    pytest.importorskip('shapefile'); pytest.importorskip('pyproj'); d=demo(crs='EPSG:3763'); lines,_=line_features(d,step=1)
    shapefile(tmp_path/'lines.shp',lines,d.metadata['crs'],'lines'); shapefile(tmp_path/'grid.shp',grid_features(d),d.metadata['crs'],'grid')
    assert len(read_overlay(tmp_path/'lines.shp',d.metadata['crs']))==2
    assert len(read_overlay(tmp_path/'grid.shp',d.metadata['crs']))==8


def test_geotiff_values(tmp_path):
    rio=pytest.importorskip('rasterio'); d=demo(crs='EPSG:3763'); path=tmp_path/'values.tif'; info=geotiff(path,d,10.)
    assert (info['width'],info['height'])==(4,2)
    with rio.open(path) as src:
        assert src.crs.to_epsg()==3763; assert np.isnan(src.nodata)
        np.testing.assert_array_equal(src.read(1),[[8,7,6,5],[8,7,6,5]])


def test_bad_geometry():
    with pytest.raises(ValueError): transform_geometry(dict(type='Point',coordinates=[float('nan'),0]),lambda x,y:(x,y))


def test_render_png(tmp_path):
    d=demo(); lines,_=line_features(d,step=1); fig=figure(d,lines); path=tmp_path/'map.png'; fig.savefig(path); assert path.read_bytes().startswith(b'\x89PNG'); fig.clear()


def test_previous_reader_real_binary(tmp_path):
    shape=(2,3,4); root=write_fixture(tmp_path,shape,3)
    result=compare_readers(heads=root/'heads.hds',budget=root/'budget.cbc',shape=shape,cache_mib=0)
    assert result['numeric_exact'] and result['all_saved_states_checked']
    assert result['head_checked_states']==3 and result['cbc_checked_states']==3 and result['cbc_terms_checked']==3
    assert all(v['samples']==3 for v in result['metrics'].values()) and result['rss_stages']


def test_benchmark_cli(tmp_path):
    from pump_viewer.benchmark_cli import main
    root=write_fixture(tmp_path,(2,3,4),3); out=tmp_path/'report.json'
    assert main(['--heads',str(root/'heads.hds'),'--budget',str(root/'budget.cbc'),'--shape','2','3','4','--max-states','2','--output',str(out)])==0
    result=json.loads(out.read_text()); assert result['numeric_exact'] and not result['all_saved_states_checked']


@pytest.fixture(scope='module')
def real(tmp_path_factory):
    pytest.importorskip('flopy'); exe=shutil.which(os.environ.get('PV_MF6_EXE','mf6'))
    if not exe: pytest.skip('mf6 executable unavailable')
    script=Path(__file__).resolve().parents[3]/'scripts/generate_mf6_gis_demo.py'; spec=importlib.util.spec_from_file_location('gis_demo',script); mod=importlib.util.module_from_spec(spec); spec.loader.exec_module(mod)
    p=tmp_path_factory.mktemp('gis_models'); return mod.generate(p/'dis',exe),mod.generate(p/'disv',exe,disv=True)


@pytest.mark.parametrize('disv',[False,True])
def test_real_analytic(real,disv):
    p=real[int(disv)]; d=load_map(p,disv=disv,time=1.)
    assert d.metadata['crs']=='EPSG:3763'; np.testing.assert_allclose(d.values,[8,7,6,5]*2,atol=1e-7)
    lines,levels=line_features(d,step=1); assert_lines(lines,30)
    assert len(read_overlay(p/'background.geojson',d.metadata['crs']))==3


def test_real_drawdown(real):
    d=load_map(real[0],kind='drawdown',time=1.,baseline=real[0]/'baseline.npz'); np.testing.assert_allclose(d.values,[1,2,3,4]*2,atol=1e-7)
    lines,levels=line_features(d,levels=[2,3]); assert levels==[2,3] and len(lines)==2


def test_real_cli(real,tmp_path):
    from pump_viewer.cli import main
    assert main(['gis-export','--modflow',str(real[1]/'mfsim.nam'),'--disv','--step','1','--totim','1','--export',str(tmp_path),'--overlay',str(real[1]/'background.geojson')])==0
    assert {p.name for p in tmp_path.iterdir()}=={'map.png','map.json','contours.geojson','grid.geojson'}
    assert json.loads((tmp_path/'map.json').read_text())['overlay_features']==3


def test_irregular_polygon_contour():
    from pump_viewer.io.modflow.disv import Grid
    x=[0,5,15,25,40]
    g=Grid(tuple([(a,0),(b,0),(b,1),(a,1)] for a,b in zip(x,x[1:])),[[2.5,.5],[10,.5],[20,.5],[32.5,.5]],[10]*4,[[0]*4],[[1]*4])
    d=MapData(g.polygons,g.centers,np.ma.array([8.,7.25,6.25,5.]),tuple({'cell2d':i+1} for i in range(4)),dict(layer=1,quantity='head',totim=1.,units='m',crs=None))
    lines,_=line_features(d,levels=[7.75]); assert len(lines)==1
    np.testing.assert_allclose(np.asarray(lines[0]['geometry']['coordinates'])[:,0],5.)


def test_pmwin_fixture_map_and_benchmark(tmp_path):
    root=Path(__file__).resolve().parents[3]; spec=importlib.util.spec_from_file_location('fixture',root/'build/make_ci_fixture.py'); mod=importlib.util.module_from_spec(spec); spec.loader.exec_module(mod)
    project,base=mod.make_fixture(tmp_path)
    (project/'pump_viewer_georef.json').write_text(json.dumps(dict(xoff=1000,yoff=2000,angrot=0,epsg=3763)))
    d=load_map(project,pmwin=True,time=12,layer=1); assert d.metadata['crs']=='EPSG:3763'; assert d.values.count()==5
    assert d.polygons[0][0].tolist()==[1000.,2015.]
    dd=load_map(project,pmwin=True,kind='drawdown',time=12,baseline=base); np.testing.assert_array_equal(dd.values.compressed(),np.full(5,3.))
    r=compare_readers(project=project,cache_mib=0); assert r['numeric_exact'] and r['head_checked_states']==1 and r['cbc_checked_states']==2 and r['cbc_terms_checked']==14 and r['cbc_layers_checked_per_term']==2


def test_pmwin_concentration(tmp_path):
    pytest.importorskip('flopy')
    root=Path(__file__).resolve().parents[3]; spec=importlib.util.spec_from_file_location('fixture',root/'build/make_ci_fixture.py'); mod=importlib.util.module_from_spec(spec); spec.loader.exec_module(mod)
    project,_=mod.make_fixture(tmp_path); extra=mod.make_extras(project,tmp_path)
    c=load_map(extra,pmwin=True,kind='concentration',component='MT3D001',time=12); assert c.values.count()==6
    np.testing.assert_allclose(c.values,np.arange(6)/10,atol=1e-7)


def test_optional_dependency_fallback(tmp_path,monkeypatch):
    import builtins
    from pump_viewer.io.gis.formats import need
    old=builtins.__import__
    def intercept(name,*a,**kw):
        if name=='shapefile': raise ImportError('test missing dependency')
        return old(name,*a,**kw)
    monkeypatch.setattr(builtins,'__import__',intercept)
    with pytest.raises(ValueError,match=r'Optional GIS dependency shapefile missing'): need('shapefile')
    p=tmp_path/'native.geojson'; geojson(p,grid_features(demo()),None); assert p.is_file()


@pytest.fixture(scope='module')
def real_transport(tmp_path_factory):
    pytest.importorskip('flopy'); exe=shutil.which(os.environ.get('PV_MF6_EXE','mf6'))
    if not exe: pytest.skip('mf6 executable unavailable')
    p=tmp_path_factory.mktemp('gis_transport'); root=Path(__file__).resolve().parents[3]
    def script(name):
        spec=importlib.util.spec_from_file_location(name,root/'scripts'/f'{name}.py'); mod=importlib.util.module_from_spec(spec); spec.loader.exec_module(mod); return mod
    sim=script('generate_mf6_gwt_demo').build_case(p/'plume',exe); ok,log=sim.run_simulation(silent=True,report=True); assert ok,'\n'.join(log)
    mod=script('generate_mf6_disv_demo'); return p/'plume',mod.generate(p/'a',exe),mod.generate(p/'b',exe,left=11.,concentration=14.)


def test_real_gwt_contours(real_transport):
    p,_,_=real_transport; d=load_map(p,kind='concentration',component='solute',time=100,layer=1)
    assert d.values.count()==199 and d.values.reshape(10,20)[5,3]==pytest.approx(44.508,abs=.01)
    lines,levels=line_features(d,levels=[10,20,30]); assert levels==[10,20,30] and len(lines)>=3


def test_real_disv_gwt_and_drawdown(real_transport):
    _,a,b=real_transport; c=load_map(a,disv=True,kind='concentration',time=1,component='solute'); np.testing.assert_allclose(c.values,7,atol=1e-7)
    assert line_features(c,levels=[6,8])==([],[])
    d=load_map(b,disv=True,kind='drawdown',baseline=a,time=1); np.testing.assert_allclose(d.values,[-3,-2.25,-1.25,0],atol=1e-7)
    assert line_features(d,levels=[-2,-1])[1]==[-2,-1]
