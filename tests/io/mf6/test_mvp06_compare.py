import json
import os
from pathlib import Path
import numpy as np
import pytest
from pump_viewer.core import (StructuredGrid, GridTransform, BoundaryConditions,
    ModelDataset, ModelMetadata, ArrayHeadSource, TimeAxis, TimePoint, TimeUnit)
from pump_viewer.io.modflow.scenario_compare import (difference, compatible, saved_index,
    compare, stats, Comparison, export)


def dataset(values, *, origin=0., unit=TimeUnit.DAYS, mask=None, time=1.):
    arr=np.array(values,dtype=float).reshape(1,2,2)
    g=StructuredGrid(1,2,2,[10.,20.],[30.,40.],np.full((2,2),10.),np.zeros((1,2,2)))
    axis=TimeAxis((TimePoint(0,0,time,time,0),),unit)
    return ModelDataset(g,GridTransform(g,x_origin=origin),BoundaryConditions(np.ones(g.shape,int) if mask is None else np.array(mask).reshape(g.shape)),
        ArrayHeadSource(arr[None],axis),ModelMetadata(name='synthetic',source_format='mf6',length_unit='m',time_unit=unit,hdry=-1e30,hnoflo=1e30))


def test_difference_sign_masks_and_statistics():
    a=dataset([1,4,8,-1e30]); b=dataset([3,1,7,5],mask=[1,1,0,1])
    v,ia,ib=difference(a,b,1)
    assert (ia,ib)==(0,0)
    assert v.compressed().tolist()==[2.,-3.]
    assert stats(v)==pytest.approx(dict(count=2,min=-3,max=2,mean=-.5,rms=np.sqrt(6.5)))


def test_drawdown_uses_both_explicit_baselines():
    a=dataset([1,2,3,4]); b=dataset([2,3,4,5]); ba=dataset([10,10,10,10]); bb=dataset([13,13,13,13])
    v,_,_=difference(a,b,1,'drawdown',ba,bb)
    np.testing.assert_array_equal(v,np.full((1,2,2),2.))
    with pytest.raises(ValueError,match='baselines'): difference(a,b,1,'drawdown')


@pytest.mark.parametrize('case',['origin','unit','geometry','time','empty'])
def test_reject_incompatible(case):
    a=dataset([1,2,3,4]); b=dataset([2,3,4,5],origin=1 if case=='origin' else 0,unit=TimeUnit.HOURS if case=='unit' else TimeUnit.DAYS,time=2 if case=='time' else 1,mask=[0,0,0,0] if case=='empty' else None)
    if case=='geometry': b.grid.delr[0]+=1
    with pytest.raises(ValueError): difference(a,b,1)


def test_png_json(tmp_path):
    result=Comparison(np.ma.array([[1.,-2.],[0.,3.]],mask=[[0,0],[1,0]]),np.array([10.,20.]),np.array([30.,40.]),dict(quantity='head',units='m',layer=1,totim=1.,time_unit='days',color_limits=[-3.,3.]))
    p=tmp_path/'map.png'; export(result,p)
    assert p.read_bytes().startswith(b'\x89PNG')
    assert json.loads((tmp_path/'map.png.json').read_text())==result.metadata


def test_cli_dispatch(monkeypatch,tmp_path):
    import pump_viewer.io.modflow.scenario_compare as mod
    from pump_viewer.cli import main
    result=Comparison(np.ma.array([[0.]]),np.array([1.]),np.array([1.]),dict(quantity='head',units='m',layer=1,totim=1.,time_unit='days',color_limits=[-1.,1.]))
    monkeypatch.setattr(mod,'compare',lambda a,b,**kw: result)
    out=tmp_path/'map.png'
    assert main(['compare','--a','a','--b','b','--totim','1','--export-map',str(out)])==0
    assert out.exists()


def test_real_scenario_pairs(tmp_path,monkeypatch):
    flopy=pytest.importorskip('flopy',minversion='3.12.0')
    exe=os.environ.get('PV_MF6_EXE')
    if not exe: pytest.skip('set PV_MF6_EXE for real solver')
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[3]/'scripts'))
    from generate_mf6_comparison_demos import generate
    root=tmp_path/'pairs'; generate(root,exe)
    for kind,folder,t,file in [('head','transient',11.,'transient.hds'),('drawdown','transient',11.,'transient.hds'),('concentration','plume',100.,'solute.ucn')]:
        a,b=(root/f'{folder}-{s}' for s in ('a','b'))
        kwargs=dict(baseline_a=a/'baseline.npz',baseline_b=b/'baseline.npz') if kind=='drawdown' else {}
        r=compare(a/'mfsim.nam',b/'mfsim.nam',kind=kind,time=t,**kwargs)
        frames=[]
        for p in (a,b):
            h=flopy.utils.HeadFile(str(p/file),precision='double',text='CONCENTRATION' if kind=='concentration' else 'HEAD')
            try:
                x=h.get_data(totim=t)
                if kind=='drawdown': x=h.get_data(kstpkper=(0,0))-x
                frames.append(x)
            finally: h.close()
        valid=~np.ma.getmaskarray(r.values)
        np.testing.assert_allclose(r.values.data[valid],(frames[1]-frames[0])[0][valid],atol=1e-10)
        assert r.values.count()==(199 if kind=='concentration' else 119)
        expected=(frames[1]-frames[0])[0][valid]
        assert r.metadata['statistics_layer']==pytest.approx(dict(count=expected.size,min=expected.min(),max=expected.max(),mean=expected.mean(),rms=np.sqrt(np.mean(expected**2))),abs=1e-10)
        out=tmp_path/f'{kind}.png'; export(r,out)
        assert out.read_bytes().startswith(b'\x89PNG') and json.loads(Path(str(out)+'.json').read_text())==r.metadata
        assert np.max(np.abs(r.values.compressed()))>0
        assert r.metadata['statistics_layer']['rms']>0
        assert r.metadata['color_limits'][0]==-r.metadata['color_limits'][1]
        if kind=='head': assert r.values[5,6]<0
        if kind=='drawdown': assert r.values[5,6]>0
        if kind=='concentration': assert r.values[5,3]>0


@pytest.mark.parametrize('kind',['head','drawdown'])
def test_compare_pipeline_and_metadata(tmp_path, monkeypatch, kind):
    from pump_viewer.io.modflow.mf6_adapter import MF6Adapter
    a, b = dataset([1,4,8,-1e30]), dataset([3,1,7,5], mask=[1,1,0,1])
    closed=[]
    for tag,d in [('a',a),('b',b)]:
        monkeypatch.setattr(d,'close',lambda tag=tag: closed.append(tag))
    monkeypatch.setattr(MF6Adapter,'load',lambda self: a if self.path.parent.name=='a' else b)
    pa=tmp_path/'a'/'mfsim.nam'; pb=tmp_path/'b'/'mfsim.nam'
    kwargs={}
    if kind=='drawdown':
        ba=tmp_path/'base-a.npz'; bb=tmp_path/'base-b.npz'
        np.savez(ba,natural_heads=np.full(a.grid.shape,10.))
        np.savez(bb,natural_heads=np.full(b.grid.shape,12.))
        kwargs=dict(baseline_a=ba,baseline_b=bb)
    r=compare(pa,pb,kind=kind,time=1.,**kwargs)
    assert sorted(closed)==['a','b']
    expected=[2.,-3.] if kind=='head' else [0.,5.]
    np.testing.assert_allclose(r.values.compressed(),expected)
    m=r.metadata
    assert m['statistics_layer']==pytest.approx(dict(count=2,min=min(expected),max=max(expected),mean=np.mean(expected),rms=np.sqrt(np.mean(np.square(expected)))))
    assert m['convention']=='B - A' and m['excluded_layer']==2
    assert m['color_limits'][0]==-m['color_limits'][1]


def test_compare_gwt_independent_axis_and_mask(tmp_path,monkeypatch):
    import struct
    from pump_viewer.io.modflow.mf6_adapter import MF6Adapter
    from pump_viewer.io.mt3dms.model import IcbundMask, TransportComponent, TransportInventory
    a,b=dataset([1,2,3,4]),dataset([2,3,4,5])
    for tag,ds,values,mask in [('a',a,[0,3,5,1e30],[1,1,0,1]),('b',b,[0,7,8,2],[1,1,1,1])]:
        path=tmp_path/f'{tag}.ucn'
        with path.open('wb') as f:
            f.write(struct.pack('<iidd16siii',1,1,50.,50.,b'CONCENTRATION'.ljust(16),2,2,1))
            f.write(np.asarray(values,dtype='<f8').tobytes())
        domain=IcbundMask(np.asarray(mask).reshape(ds.grid.shape),str(path),'ok')
        c=TransportComponent('solute','solute',str(path),units='model units (mass/volume)',mask=domain,cinact=1e30,metadata={'format':'mf6-gwt','tdis_times':{(0,0):50.}})
        ds.metadata.gwt_inventory=TransportInventory(str(tmp_path),[],[c],domain,[])
    monkeypatch.setattr(MF6Adapter,'load',lambda self: a if self.path.parent.name=='a' else b)
    r=compare(tmp_path/'a'/'mfsim.nam',tmp_path/'b'/'mfsim.nam',kind='concentration',time=50.,component='solute')
    assert r.metadata['component']=='solute'
    assert r.values.compressed().tolist()==[0.,4.]
    with pytest.raises(ValueError,match='saved state'):
        compare(tmp_path/'a'/'mfsim.nam',tmp_path/'b'/'mfsim.nam',kind='concentration',time=1.)
