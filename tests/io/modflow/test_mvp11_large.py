"""MVP-11: exactness, bounded caching, indexed CBC, DISV spatial/LOD."""
from contextlib import ExitStack
from pathlib import Path
from threading import Event
from types import SimpleNamespace
import os
import struct
import sys
import numpy as np
import pytest
from pump_viewer.analysis.lod import sample_ids
from pump_viewer.analysis.work import Cancelled, checkpoint, work_scope
from pump_viewer.benchmark_cli import write_fixture, eager_head, eager_cbc, run_case
from pump_viewer.io.mapped import ArrayCache, mapped_array, cache_limit
from pump_viewer.io.modflow.mf6_adapter import MF6HeadSource
from pump_viewer.io.modflow import disv as d
from pump_viewer.io.budget.reader import CellByCellBudgetSource
from pump_viewer.io.budget.mf6 import MF6BudgetSource


@pytest.mark.parametrize('text,filename',[('HEAD','heads.hds'),('CONCENTRATION','solute.ucn')])
def test_exact_layer_and_frame_read(tmp_path,text,filename):
    shape=(3,4,5); path=write_fixture(tmp_path,shape,3)/filename
    with MF6HeadSource(path,nlay=3,nrow=4,ncol=5,expected_text=text,cache_bytes=320) as src:
        assert src.disk_reads==0 and src.disk_bytes==0
        for i in range(3):
            before=src.disk_bytes; a=src.read_layer(i,1)
            assert src.disk_bytes-before==4*5*8
            expected=eager_head(path,shape,i)
            np.testing.assert_array_equal(a,expected[1]); np.testing.assert_array_equal(src.read_frame(i),expected)
            assert src.cache.bytes<=320 and src.cache.peak<=320


def test_cache_isolation_and_lru(tmp_path):
    path=write_fixture(tmp_path,(2,2,2),3)/'heads.hds'
    with MF6HeadSource(path,nlay=2,cache_bytes=64) as s:
        a=s.read_layer(0,0); before=a.copy(); a[:]=-99
        assert s.disk_reads==1
        np.testing.assert_array_equal(s.read_layer(0,0),before); assert s.disk_reads==1
        s.read_layer(0,1); s.read_layer(0,0); s.read_layer(1,0)
        assert s.cache.bytes==64; assert len(s.cache.items)==2
        s.read_layer(0,1); assert s.disk_reads==4
    assert s.cache.bytes==0
    with pytest.raises(ValueError,match='closed'): s.read_layer(0,0)


@pytest.mark.parametrize('limit',[0,31])
def test_oversize_never_cached(tmp_path,limit):
    path=write_fixture(tmp_path,(1,2,2),2)/'heads.hds'
    with MF6HeadSource(path,nlay=1,cache_bytes=limit) as s:
        np.testing.assert_equal(s.read_layer(0,0),s.read_layer(0,0))
        assert s.cache.bytes==0 and s.cache.peak==0 and s.disk_reads==2


def test_mapped_unaligned_big_endian(tmp_path):
    path=tmp_path/'unaligned.bin'; a=np.arange(12,dtype='>f8').reshape(3,4)
    path.write_bytes(b'abc'+a.tobytes())
    with path.open('rb') as f:
        result=mapped_array(f,3,'>f8',(3,4)); np.testing.assert_array_equal(result,a)
        with pytest.raises(ValueError,match='truncated'): mapped_array(f,4,'>f8',(3,4))
    result[0,0]=77.; assert np.frombuffer(path.read_bytes()[3:],'>f8')[0]==0


def test_cache_env(monkeypatch):
    monkeypatch.setenv('PV_RESULT_CACHE_MIB','1.25'); assert cache_limit()==1310720
    monkeypatch.setenv('PV_RESULT_CACHE_MIB','nan')
    with pytest.raises(ValueError): cache_limit()
    c=ArrayCache(8); c.put(1,np.array([2.],dtype=float)); c.put(2,np.array([3.],dtype=float)); assert c.get(1) is None and c.bytes==8


def test_cancelled_frame_and_index(tmp_path):
    path=write_fixture(tmp_path,(2,2,2),2)/'heads.hds'; stop=Event(); stages=[]
    with MF6HeadSource(path,nlay=2) as src:
        with work_scope(stop,stages.append):
            checkpoint('read'); stop.set()
            with pytest.raises(Cancelled): src.read_frame(0)
        assert stages==['read'] and src.disk_reads==0
        with pytest.raises(Cancelled):
            with work_scope(stop): MF6HeadSource(path,nlay=2)
        assert src.read_frame(0).shape==(2,2,2)


def test_classic_cbc_layer_exact(tmp_path):
    shape=(3,4,5); path=write_fixture(tmp_path,shape,3)/'budget.cbc'
    c=CellByCellBudgetSource(path,shape,precision='double',endian='<')
    for i in range(3):
        for k in range(3): np.testing.assert_array_equal(c.read_layer(i,'STO-SS',k),eager_cbc(path,shape,i)[k])
    with pytest.raises(IndexError): c.read_layer(0,'STO-SS',3)


def fake_mf6(monkeypatch,path,shape,records,offsets=None):
    dtype=[('kstp','i4'),('kper','i4'),('text','S16'),('totim','f8'),('delt','f8'),('imeth','i4'),('nlay','i4'),('nrow','i4'),('ncol','i4')]
    class Fake:
        recordarray=np.array([(1,1,b'WEL',1.,1.,m,-shape[0],shape[1],shape[2]) for m,_ in records],dtype=dtype)
        iposarray=np.array(offsets if offsets is not None else [0]*len(records))
        realtype=np.float64
        def __init__(self,*args,**kwargs): pass
        def get_data(self,idx):
            if records[idx][0] in (0,1): pytest.fail('dense CBC should be mapped, not eagerly decoded')
            return [records[idx][1]]
        def close(self): pass
    monkeypatch.setitem(sys.modules,'flopy.utils',SimpleNamespace(CellBudgetFile=Fake))
    return MF6BudgetSource(path,shape,{(0,0):1.},{(0,0):1.})


def test_mf6_dense_offset_and_gross(tmp_path,monkeypatch):
    shape=(3,2,4); a=np.arange(24,dtype='<f8').reshape(shape)-12
    path=tmp_path/'fake.cbc'; path.write_bytes(b'odd'+a.tobytes())
    s=fake_mf6(monkeypatch,path,shape,[(1,None)],offsets=[3])
    try:
        np.testing.assert_array_equal(s.read_layer(0,'WEL',1),a[1]); t=s.gross_term(0,'WEL',np.ones(shape,bool))
        assert (t.inflow,t.outflow)==(66.,78.)
    finally:s.close()


def test_mf6_sparse_net_keeps_gross_signs(tmp_path,monkeypatch):
    a=np.array([(1,4.),(1,-3.),(5,-2.),(7,8.)],dtype=[('node','i4'),('q','f8')])
    s=fake_mf6(monkeypatch,tmp_path/'s.cbc',(2,2,2),[(6,a)])
    try:
        np.testing.assert_equal(s.read_layer(0,'WEL',0),[[1,0],[0,0]])
        np.testing.assert_equal(s.read_layer(0,'WEL',1),[[-2,0],[8,0]])
        term=s.gross_term(0,'WEL',np.ones((2,2,2),bool)); assert (term.inflow,term.outflow)==(12.,5.)
    finally:s.close()


def test_real_flopy_dense_cbc(tmp_path):
    flopy=pytest.importorskip('flopy'); shape=(3,4,5); path=write_fixture(tmp_path,shape,3)/'budget.cbc'
    times={(i,0):float(i+1) for i in range(3)}; src=MF6BudgetSource(path,shape,times,{k:1. for k in times})
    try:
        for i in range(3):
            assert src._dense(i) is not None
            eager=src._file.get_data(idx=i)[0]
            np.testing.assert_array_equal(src.read_layer(i,'STO-SS',2),eager[2]); np.testing.assert_array_equal(eager,eager_cbc(path,shape,i))
    finally:src.close()


def test_classic_ucn_layer_uses_offsets(tmp_path,monkeypatch):
    pytest.importorskip('flopy')
    from pump_viewer.io.mt3dms import UcnComponentSource
    frames=np.arange(2*3*4*5,dtype=np.float32).reshape(2,3,4,5)
    path=tmp_path/'classic.ucn'
    with path.open('wb') as f:
        for i,frame in enumerate(frames):
            for k,layer in enumerate(frame):
                f.write(struct.pack('<iiif16siii',i+1,i+1,1,float(i+1),b'CONCENTRATION'.ljust(16),5,4,k+1))
                f.write(layer.astype('<f4').tobytes())
    src=UcnComponentSource(path,(3,4,5))
    try:
        assert src._offsets
        monkeypatch.setattr(src,'read_frame',lambda *_: pytest.fail('layer read decoded full frame'))
        np.testing.assert_array_equal(src.read_layer(1,2),frames[1,2]); assert src._layer_cache.bytes<=src._layer_cache.limit
    finally:src.close()


def rectangular_grid(nx=12,ny=9):
    # Varied cell widths and heights, translated from the origin.
    x=np.r_[1000.,1000.+np.cumsum(np.linspace(.5,2.,nx))]; y=np.r_[2000.,2000.+np.cumsum(np.linspace(.7,1.8,ny))]
    p=tuple([(x[i],y[j]),(x[i+1],y[j]),(x[i+1],y[j+1]),(x[i],y[j+1])] for j in range(ny) for i in range(nx))
    xy=np.array([(np.mean([x[i],x[i+1]]),np.mean([y[j],y[j+1]])) for j in range(ny) for i in range(nx)])
    n=len(p); return d.Grid(p,xy,np.ones(n)*10,np.zeros((1,n)),np.ones((1,n),int)),x,y


def test_index_point_exact_and_candidates():
    g,x,y=rectangular_grid()
    for i,q in enumerate(g.centers):
        assert g.locate(*q)==i and g.spatial_index.point(q)==[i]
    with pytest.raises(ValueError,match='ambiguous'): g.locate(x[1],(y[0]+y[1])/2)
    with pytest.raises(ValueError): g.locate(x[-1]+1,y[0])


def test_index_section_matches_brute_force():
    g,x,y=rectangular_grid(); a=np.array([x[0]-.2,y[0]+.31]); b=np.array([x[-1]+.2,y[-1]-.23]); length=np.linalg.norm(b-a)
    expected=sorted((r[0]*length,r[1]*length,i) for i,p in enumerate(g.polygons) if (r:=d.clip_segment(p,a,b)) is not None)
    np.testing.assert_allclose(g.intervals(a,b),expected)
    assert len(g.spatial_index.segment(a,b))<len(g.polygons)
    reverse=g.intervals(b,a); assert [r[2] for r in reverse]==[r[2] for r in expected[::-1]]


def test_disv_layer_does_not_read_frame(tmp_path,monkeypatch):
    shape=(2,1,4); path=write_fixture(tmp_path,shape,2)/'heads.hds'; g,_,_=rectangular_grid(4,1)
    p=object.__new__(d.Project); p.stack=ExitStack(); p.grid=d.Grid(g.polygons,g.centers,g.top,[[5]*4,[0]*4],[[1]*4,[1,0,1,1]])
    p.head=p.stack.enter_context(MF6HeadSource(path,nlay=2,nrow=1,ncol=4)); p.concentration=None
    try:
        expected=p.read('head',2)[1]; monkeypatch.setattr(p.head,'read_frame',lambda *_: pytest.fail('eager DISV map read'))
        np.testing.assert_array_equal(p.read_layer('head',2,1).compressed(),expected.compressed()); assert np.ma.getmaskarray(p.read_layer('head',2,1)).tolist()==[False,True,False,False]
    finally:p.close()


def test_lod_sampling_preserves_valid_original_ids():
    valid=np.ones(1000,bool); valid[::4]=False
    a=sample_ids(valid,100); b=sample_ids(valid,100); assert len(a)==100 and np.unique(a).size==100 and np.all(valid[a]); np.testing.assert_equal(a,b)
    assert len(sample_ids(valid,None))==750
    with pytest.raises(ValueError):sample_ids(valid,0)


def test_disv_lod_mesh_matches_source_values():
    pytest.importorskip('pyvista'); g,_,_=rectangular_grid(); v=np.ma.array(np.arange(g.shape[1],dtype=float).reshape(g.shape)); mesh=d.mesh(g,v,max_cells=8)
    assert int(mesh.field_data['pv_displayed_cells'][0])==8
    assert int(mesh.field_data['pv_source_cells'][0])==g.shape[1]
    nodes=np.asarray(mesh.cell_data['node'],int); assert len(np.unique(nodes))==8
    np.testing.assert_array_equal(mesh.cell_data['value'],v.ravel()[nodes-1])


def test_benchmark_smoke(tmp_path):
    report=run_case(tmp_path,(2,3,5),3,cache_mib=0)
    assert report['numeric_exact'] and report['cache_peak_bytes']==[0,0] and report['cells']==30
    assert report['spatial']['point_candidates']==1 and report['spatial']['section_candidates']==5
