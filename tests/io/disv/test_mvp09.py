import csv
import os
import shutil
from pathlib import Path
from types import SimpleNamespace
import importlib.util
import numpy as np
import pytest
from pump_viewer.io.modflow import disv as d


def grid():
    x=[0,5,15,25,40]
    return d.Grid(tuple([(a,0),(b,0),(b,1),(a,1)] for a,b in zip(x,x[1:])),np.array([[2.5,.5],[10,.5],[20,.5],[32.5,.5]]),np.full(4,10.),np.zeros((1,4)),np.ones((1,4),int))


def test_polygon_orientation():
    p=d.polygon([(0,0),(0,1),(1,1),(1,0),(0,0)])
    assert len(p)==4 and d.cross(p[1]-p[0],p[2]-p[1])>0


@pytest.mark.parametrize('bad',[[(0,0),(1,0),(2,0)],[(0,0),(2,0),(1,.5),(2,2),(0,2)],[(0,0),(1,1),(0,1),(1,0)]])
def test_reject_bad_polygon(bad):
    with pytest.raises(ValueError): d.polygon(bad)


def test_probe():
    g=grid(); assert g.locate(10,.5)==1
    for p in [(5,.5),(50,.5)]:
        with pytest.raises(ValueError): g.locate(*p)


def test_section():
    g=grid(); assert np.allclose(g.intervals((0,.5),(40,.5)),[(0,5,0),(5,15,1),(15,25,2),(25,40,3)])
    assert [r[2] for r in g.intervals((40,.5),(0,.5))]==[3,2,1,0]


def test_shape_geometry():
    a,b=grid(),grid(); a.compatible(b); b.botm[0,0]=-1
    with pytest.raises(ValueError): a.compatible(b)


def test_invalid_active_thickness():
    g=grid()
    with pytest.raises(ValueError): d.Grid(g.polygons,g.centers,g.top,np.full((1,4),10.),g.domain)


def test_render(tmp_path):
    g=grid(); v=np.ma.array([[8,7.25,6.25,5]],mask=[[0,0,1,0]])
    for name,fig in [('map',d.figure_map(g,v[0],'Head','m')),('section',d.figure_section(g,v,[0,.5,40,.5],'Head','m'))]:
        path=tmp_path/(name+'.png'); d.png(fig,path); assert path.read_bytes().startswith(b'\x89PNG')


def test_compare():
    a=SimpleNamespace(grid=grid(),unit='days',component='solute',values=lambda *a: np.ma.array([[8.,7.25,6.25,5.]])); b=SimpleNamespace(grid=grid(),unit='days',component='solute',values=lambda *a: np.ma.array([[11.,9.5,7.5,5.]]))
    assert np.allclose(d.compare(a,b,'head',1),[[3,2.25,1.25,0]])
    b.component='other'
    with pytest.raises(ValueError): d.compare(a,b,'concentration',1)


def test_mesh():
    pytest.importorskip('pyvista'); g=grid(); m=d.mesh(g,np.ma.array([[8.,7.25,6.25,5.]])); assert m.n_cells==8; assert np.allclose(m.cell_data['value'],np.repeat([8,7.25,6.25,5],2)); assert np.allclose(m.compute_cell_sizes().cell_data['Volume'].sum(),400.)


@pytest.fixture(scope='module')
def real(tmp_path_factory):
    pytest.importorskip('flopy'); exe=shutil.which(os.environ.get('PV_MF6_EXE','mf6'))
    if not exe: pytest.skip('mf6 executable unavailable')
    root=tmp_path_factory.mktemp('disv'); script=Path(__file__).resolve().parents[3]/'scripts/generate_mf6_disv_demo.py'
    spec=importlib.util.spec_from_file_location('disv_demo',script); mod=importlib.util.module_from_spec(spec); spec.loader.exec_module(mod)
    return mod.generate(root/'a',exe),mod.generate(root/'b',exe,left=11.,concentration=14.),mod.generate_refined(root/'refined',exe)


def test_real_fields(real):
    from flopy.utils import HeadFile
    a,b,_=real
    with d.Project(a) as p,d.Project(b) as q:
        assert p.grid.shape==(1,4); assert np.allclose(p.read('head',1),[[8,7.25,6.25,5]],atol=1e-7)
        assert np.allclose(p.read('concentration',1),7,atol=1e-7)
        for filename,text,kind in [('flow.hds','HEAD','head'),('solute.ucn','CONCENTRATION','concentration')]:
            f=HeadFile(str(a/filename),text=text,precision='double')
            try: assert np.allclose(p.read(kind,1),f.get_data(totim=1).reshape(1,4))
            finally: f.close()
        assert np.allclose(d.compare(p,q,'head',1),[[3,2.25,1.25,0]],atol=1e-7)
        assert np.allclose(q.values('drawdown',1,a),[[-3,-2.25,-1.25,0]],atol=1e-7)
        assert np.allclose(d.compare(p,q,'concentration',1),7,atol=1e-7)


def test_real_budget(real):
    a,_,_=real
    with d.Project(a) as p:
        r=d.zonebudget(p,a/'zones.npy',1); assert r==d.zonebudget(p,a/'zones.csv',1)
        assert len(r['transfers'])==1 and r['transfers'][0]['from_zone']==1 and r['transfers'][0]['to_zone']==2
        assert r['transfers'][0]['rate']==pytest.approx(1,abs=1e-7)
        for row in r['totals']: assert row['inflow']==pytest.approx(1,abs=1e-7) and row['outflow']==pytest.approx(1,abs=1e-7)


def test_real_calibration(real,tmp_path):
    a,_,_=real
    with d.Project(a) as p:
        rows,m=d.calibration(p,a/'measurements.csv'); assert m['excluded']==0; assert m['statistics']['rmse']==pytest.approx(np.sqrt(.05),abs=1e-7)
        d.export_calibration(p,rows,m,tmp_path,1,1); assert len(list(tmp_path.glob('*.png')))==3


def test_real_cli(real,tmp_path):
    from pump_viewer.disv_cli import main
    a,_,_=real; path=tmp_path/'map.png'; assert main(['--modflow',str(a),'--totim','1','--probe','10','.5','--export-map',str(path)])==0
    assert path.is_file() and Path(str(path)+'.json').is_file()


def test_refined_polygons():
    # Coarse pentagon shares two edges with smaller cells; true nonrectangular topology.
    polys=([(0,0),(2,0),(2,1),(2,2),(0,2)],[(2,0),(4,0),(4,1),(2,1)],[(2,1),(4,1),(4,2),(2,2)])
    g=d.Grid(polys,[[1,1],[3,.5],[3,1.5]],[10,10,10],[[5,5,5],[0,0,0]],[[1,1,1],[1,0,1]])
    assert g.locate(3,1.5)==2; assert g.shape==(2,3)
    assert np.allclose(g.intervals((0,1.5),(4,1.5)),[(0,2,0),(2,4,2)])
    with pytest.raises(ValueError): g.intervals((0,1),(4,1))


def test_rotated_triangle():
    g=d.Grid(([(1000,2000),(1002,2000),(1000,2002)],),[[1000.5,2000.5]],[4],[[0]],[[1]],(1000,2000,0))
    assert g.locate(1000.5,2000.5)==0
    assert np.allclose(g.intervals((999,2000.5),(1003,2000.5)),[(1,2.5,0)])


@pytest.mark.parametrize('command,args,expected',[
    ('comparison_cli',['--a','a','--b','b','--totim','1','--export-map','map.png'],['--compare','b']),
    ('calibration_cli',['--modflow','a','--observations','obs.csv','--export','out'],['--observations','obs.csv']),
    ('zonebudget_cli',['--modflow','a','--zones','z.npy','--export','out'],['--zones','z.npy'])])
def test_existing_cli_dispatch(monkeypatch,command,args,expected):
    import importlib
    from pump_viewer import disv_cli
    seen=[]
    def run(argv): seen.extend(argv); return 0
    monkeypatch.setattr(disv_cli,'main',run)
    module=importlib.import_module('pump_viewer.'+command)
    assert module.main(['--disv',*args])==0
    assert expected[0] in seen and seen[seen.index(expected[0])+1]==expected[1]


def test_real_refined(real):
    _,_,ref=real
    with d.Project(ref) as p:
        v=p.read('head',1); assert p.grid.shape==(2,3) and len(p.grid.polygons[0])==5
        assert v.count()==5 and np.ma.is_masked(v[1,1]); assert np.allclose(v.compressed(),7.,atol=1e-7)
        assert p.grid.locate(103.,201.5)==2
        assert np.allclose(p.grid.intervals((100.,201.5),(104.,201.5)),[(0,2,0),(2,4,2)])


def test_multilayer_binary_layout(tmp_path):
    import struct
    from contextlib import ExitStack
    from pump_viewer.core import TimeUnit
    path=tmp_path/'heads.hds'
    with path.open('wb') as f:
        for k,values in enumerate(([8.,7.,6.,5.],[4.,1e30,-1e30,2.]),1):
            f.write(struct.pack('<iidd16siii',1,1,1.,1.,b'HEAD            ',4,1,k)); f.write(np.asarray(values,dtype='<f8').tobytes())
    g=grid(); p=object.__new__(d.Project); p.stack=ExitStack(); p.grid=d.Grid(g.polygons,g.centers,g.top,[[5]*4,[0]*4],[[1]*4,[1,1,1,0]])
    p.unit=TimeUnit.DAYS; p.times={(0,0):1.}
    try:
        p.head=p._source(path,'HEAD'); v=p.read('head',1.)
        assert v.shape==(2,4) and v.count()==5 and v[1,0]==4.
        assert np.ma.getmaskarray(v)[1].tolist()==[False,True,True,True]
    finally: p.close()


def test_grb_validation_without_solver():
    g=grid(); mg=SimpleNamespace(get_cell_vertices=lambda i: np.roll(g.polygons[i],1,axis=0),xcellcenters=g.centers[:,0],ycellcenters=g.centers[:,1],xoffset=0.,yoffset=0.,angrot=0.)
    b=SimpleNamespace(grid_type='DISV',nlay=1,ncpl=4,modelgrid=mg,top=g.top,bot=g.botm,idomain=g.domain)
    d.validate_grb(g,b); b.bot=g.botm-1
    with pytest.raises(ValueError,match='botm'): d.validate_grb(g,b)
