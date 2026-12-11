"""MF6 tests independent of Qt; real solver tests enabled by PV_MF6_EXE."""
import importlib.util
import os
from pathlib import Path
import struct
import sys
import types
import numpy as np
import pytest
from pump_viewer.io.modflow.mf6_adapter import MF6HeadSource
from pump_viewer.io.budget.mf6 import MF6BudgetSource, split_flows
from pump_viewer.io.budget.service import ZoneBudgetService
from pump_viewer.core.validation import check_source


def test_index_validation_does_not_read_frames(tmp_path, monkeypatch):
    p=tmp_path/'heads.hds'
    with p.open('wb') as f:
        for step in (1,2):
            for k in (1,2):
                f.write(struct.pack('<iidd16siii',step,1,float(step),float(step),b'HEAD'.ljust(16),3,2,k))
                f.write(np.full((2,3),step+k,dtype='<f8').tobytes())
    src=MF6HeadSource(p,nlay=2,nrow=2,ncol=3)
    try:
        original=src.read_frame
        monkeypatch.setattr(src,'read_frame',lambda _: pytest.fail('eager frame read'))
        check_source(src,(2,2,3),'heads')
        np.testing.assert_equal(original(1)[1],np.full((2,3),4.))
    finally: src.close()


def test_gross_flow_list_preserves_opposite_signs():
    a=np.array([(1,4.),(1,-3.),(2,-2.)],dtype=[('node','i4'),('q','f8')])
    t=split_flows('WEL',a)
    assert (t.inflow,t.outflow)==(4.,5.)


def test_cbc_index_filters_diagnostics_and_internal_flows(monkeypatch,tmp_path):
    class Fake:
        recordarray=np.array([(1,1,b'FLOW-JA-FACE',1.,1.),(1,1,b'DATA-SPDIS',1.,1.),(1,1,b'WEL',1.,1.),(1,1,b'WEL',1.,1.),(1,1,b'CHD',1.,1.)],dtype=[('kstp','i4'),('kper','i4'),('text','S16'),('totim','f8'),('delt','f8')])
        def __init__(self,*a,**k): pass
        def get_data(self,idx):
            assert idx not in (0,1)
            return [np.array([3.,-4.]) if idx in (2,3) else np.array([2.])]
        def close(self): pass
    monkeypatch.setitem(sys.modules,'flopy.utils',types.SimpleNamespace(CellBudgetFile=Fake))
    src=MF6BudgetSource(tmp_path/'case.cbc',(1,2,3),{(0,0):1.},{(0,0):1.})
    try:
        svc=ZoneBudgetService(src,deltas={(0,0):1.})
        r=svc.record(0,cumulative=True)
        assert r.rate_totals[:3]==(8.,8.,0.)
        assert r.volume_totals==r.rate_totals
        with pytest.raises(ValueError,match='whole-model'): svc.record(0,'layer',0)
    finally: src.close()


def _generator():
    p=Path(__file__).resolve().parents[3]/'scripts/generate_mf6_demos.py'
    spec=importlib.util.spec_from_file_location('mf6_demos',p)
    module=importlib.util.module_from_spec(spec); spec.loader.exec_module(module)
    return module


@pytest.mark.parametrize('case,shape,nframes',[('twri',(5,15,15),1),('transient',(2,10,12),11)])
def test_real_solver_and_flopy_agreement(tmp_path,case,shape,nframes):
    flopy=pytest.importorskip('flopy',minversion='3.12.0')
    exe=os.environ.get('PV_MF6_EXE')
    if not exe: pytest.skip('set PV_MF6_EXE to run real MF6 acceptance tests')
    folder=tmp_path/case
    sim=_generator().build_case(folder,case,exe)
    ok,log=sim.run_simulation(silent=True,report=True)
    assert ok,'\n'.join(log)
    from pump_viewer.io.modflow import load_modflow_project
    from pump_viewer.io.budget import BudgetProject
    from pump_viewer.analysis import HeadValidity
    ds=load_modflow_project(folder/'mfsim.nam')
    h=flopy.utils.HeadFile(str(folder/f'{case}.hds'),precision='double')
    project=None
    try:
        assert ds.grid.shape==shape
        assert len(ds.heads.time_axis)==nframes
        assert ds.metadata.source_format=='mf6'
        project=BudgetProject.from_dataset(ds)
        assert len(project.keys)==nframes, project.errors
        # Independently compare saved flow totals with the model's listing, which
        # uses rounded printed values. The demo writes a budget for every step.
        listing=flopy.utils.Mf6ListBudget(str(folder/f'{case}.lst'),timeunit=ds.metadata.time_unit.value)
        rates,_=listing.get_budget()
        assert len(rates)==nframes
        for i,key in enumerate(h.get_kstpkper()):
            frame=ds.get_heads(i)
            np.testing.assert_array_equal(frame,h.get_data(kstpkper=key))
            validity=HeadValidity.classify(frame,ds.boundaries.ibound,hdry=ds.metadata.hdry,hnoflo=ds.metadata.hnoflo)
            if case=='transient': assert not validity.valid[0,0,5]
            r=project.record(key)
            assert abs(r.rate_totals[3])<0.1, r
            np.testing.assert_allclose(r.rate_totals[:2], [rates[i]['TOTAL_IN'],rates[i]['TOTAL_OUT']],rtol=2e-4,atol=1e-6)
            assert not {'FLOW-JA-FACE','DATA-SPDIS','DATA-SAT'} & {t.name for t in r.rates}
        if case=='transient': assert ds.get_heads(nframes-1)[0,5,6]<ds.get_heads(0)[0,5,6]
    finally:
        if project and project.cbc: project.cbc.close()
        ds.close(); h.close()


def test_dispatch_mfsim_file_and_directory(tmp_path, monkeypatch):
    from pump_viewer.io.modflow import load_modflow_project
    from pump_viewer.io.modflow.mf6_adapter import MF6Adapter
    nam=tmp_path/'mfsim.nam'; nam.touch(); (tmp_path/'gwf.nam').touch()
    monkeypatch.setattr(MF6Adapter,'load',lambda self:self.path)
    assert load_modflow_project(nam)==nam
    assert load_modflow_project(tmp_path)==nam


def test_nonfinite_budget_rejected():
    with pytest.raises(ValueError,match='nonfinite'):
        split_flows('WEL',np.array([np.nan]))


def test_adapter_uses_oc_and_maps_idomain(tmp_path, monkeypatch):
    from pump_viewer.io.modflow import load_modflow_project
    from pump_viewer.io.modflow.mf6_adapter import MF6Error
    def data(x):
        return types.SimpleNamespace(array=x,get_data=lambda:x)
    obj=types.SimpleNamespace
    nam=tmp_path/'mfsim.nam'; nam.touch()
    dis=obj(package_type='dis',filename='test.dis',nlay=data(2),nrow=data(2),ncol=data(3),
            delr=data([2.,3.,4.]),delc=data([4.,5.]),top=data(np.full((2,3),20.)),
            botm=data(np.array([np.full((2,3),10.),np.zeros((2,3))])),
            idomain=data(np.array([[[1,0,-1],[1,1,1]],[[1,1,1],[1,1,1]]])),length_units=data('meters'))
    oc=obj(package_type='oc',filename='test.oc',head_filerecord=data([('named-output.bin',)]),budget_filerecord=data(None))
    model=obj(name='test',model_type='gwf6',packagelist=[dis,oc],model_ws=str(tmp_path),
              name_file=obj(filename='test.nam'),modelgrid=obj(xoffset=10.,yoffset=20.,angrot=15.),
              get_package=lambda n:{'DIS':dis,'OC':oc}.get(n))
    sim=obj(model_names=['test'],get_model=lambda n:model,tdis=obj(filename='test.tdis',time_units=data('days'),perioddata=data([(2.,2,1.)]),
             ats_filerecord=object(),_ats_filerecord=data(None)))
    fake=obj(mf6=obj(MFSimulation=obj(load=lambda **kw:sim)))
    monkeypatch.setitem(sys.modules,'flopy',fake)
    with (tmp_path/'named-output.bin').open('wb') as f:
        for step in (1,2):
            for k in (1,2):
                f.write(struct.pack('<iidd16siii',step,1,float(step),float(step),b'HEAD'.ljust(16),3,2,k))
                f.write(np.full((2,3),step+k,dtype='<f8').tobytes())
    ds=load_modflow_project(nam)
    try:
        assert ds.metadata.source_format=='mf6'
        assert ds.boundaries.ibound[0,0].tolist()==[1,0,0]
        assert ds.metadata.idomain[0,0].tolist()==[1,0,-1]  # preserve raw MF6 domain for VTK
        assert ds.transform.rotation_deg==15.
        assert len(ds.heads.time_axis)==2
        assert ds.get_heads(1)[1,1,2]==4.
        from pump_viewer.io.budget import BudgetProject
        project=BudgetProject.from_dataset(ds)
        assert not project.keys and project.cbc is None
    finally: ds.close()
    dis.length_units=data('feet')
    with pytest.raises(MF6Error,match='METERS'): load_modflow_project(nam)


@pytest.mark.parametrize('rows', [None, []])
def test_ats_template_without_active_record(rows):
    from pump_viewer.io.modflow.mf6_adapter import _reject_ats
    class Tdis:
        ats_filerecord = object()  # FloPy class-level ListTemplateGenerator
        def __init__(self):
            self._ats_filerecord = types.SimpleNamespace(get_data=lambda: rows)
    _reject_ats(Tdis())


def test_ats_active_record_is_rejected():
    from pump_viewer.io.modflow.mf6_adapter import _reject_ats, MF6Error
    tdis = types.SimpleNamespace(ats_filerecord=object(),
                                 _ats_filerecord=types.SimpleNamespace(get_data=lambda: [('test.ats',)]))
    with pytest.raises(MF6Error, match='Adaptive time stepping'):
        _reject_ats(tdis)


def test_unknown_filerecord_api_fails_closed():
    from pump_viewer.io.modflow.mf6_adapter import _reject_ats, MF6Error
    with pytest.raises(MF6Error, match='FloPy data field unavailable'):
        _reject_ats(types.SimpleNamespace(ats_filerecord=object()))


@pytest.mark.parametrize('active', [False, True])
def test_real_flopy_tdis_filerecord(tmp_path, active):
    """Exercise the real 3.12 generated class without requiring mf6 executable."""
    flopy = pytest.importorskip('flopy', minversion='3.12.0')
    from pump_viewer.io.modflow.mf6_adapter import _reject_ats, MF6Error
    sim = flopy.mf6.MFSimulation(sim_name='atscheck', sim_ws=str(tmp_path))
    kwargs = {'ats_perioddata': [(0, 1., 0.1, 1., 2., 2.)]} if active else {}
    tdis = flopy.mf6.ModflowTdis(sim, time_units='DAYS', nper=1,
                                 perioddata=[(1., 1, 1.)], **kwargs)
    if active:
        with pytest.raises(MF6Error, match='Adaptive time stepping'):
            _reject_ats(tdis)
    else:
        _reject_ats(tdis)


@pytest.mark.parametrize('value', [None, '', '   ', '.'])
def test_invalid_oc_output_rejected(tmp_path, value):
    from pump_viewer.io.modflow.mf6_adapter import _output, MF6Error
    oc = types.SimpleNamespace(head_filerecord=types.SimpleNamespace(get_data=lambda: [(value,)]))
    with pytest.raises(MF6Error, match='OC:'):
        _output(oc, 'head_filerecord', tmp_path, True)


def test_cbc_missing_record_and_closed_source(tmp_path, monkeypatch):
    class Fake:
        recordarray = np.array([(1, 1, b'WEL', 1., 1.)], dtype=[('kstp','i4'),('kper','i4'),('text','S16'),('totim','f8'),('delt','f8')])
        def __init__(self, *args, **kwargs): pass
        def get_data(self, idx): return []
        def close(self): pass
    monkeypatch.setitem(sys.modules, 'flopy.utils', types.SimpleNamespace(CellBudgetFile=Fake))
    source = MF6BudgetSource(tmp_path/'case.cbc', (1, 1, 1), {(0, 0): 1.}, {(0, 0): 1.})
    mask = np.ones((1, 1, 1), dtype=bool)
    try:
        with pytest.raises(ValueError, match='missing CBC record'):
            source.gross_term(0, 'WEL', mask)
    finally:
        source.close()
    with pytest.raises(ValueError, match='source is closed'):
        source.gross_term(0, 'WEL', mask)
    source.close()
