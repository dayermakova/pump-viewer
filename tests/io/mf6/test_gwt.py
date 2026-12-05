import importlib.util
import os
from pathlib import Path
import struct
from types import SimpleNamespace as NS
import numpy as np
import pytest
from pump_viewer.io.modflow.mf6_transport import select_models, concentration_source
from pump_viewer.io.modflow.mf6_adapter import MF6Error
from pump_viewer.io.mt3dms.model import TransportComponent, TransportFileError


def fake_sim(types, exchange=None):
    models = {n: NS(name=n, model_type=t) for n,t in enumerate(types)}
    # Model names are normally strings.
    for n,m in models.items(): m.name = str(n)
    return NS(model_names=list(models), get_model=models.get,
              name_file=NS(exchanges=NS(get_data=lambda: exchange)))


def test_select_coupled():
    rows = np.rec.array([('GWF6-GWT6','a.exg','0','1')], dtype=[('type','U16'),('file','U32'),('a','U16'),('b','U16')])
    flow, solute = select_models(fake_sim(['gwf6','gwt6'], rows))
    assert (flow.name, solute.name) == ('0','1')


@pytest.mark.parametrize('types,exchange', [(['gwt6'],None),(['gwf6','gwt6'],None),(['gwf6','gwf6'],None),(['gwf6','gwt6','gwt6'],None)])
def test_unsupported_models(types, exchange):
    with pytest.raises(MF6Error): select_models(fake_sim(types, exchange))


def binary(path, label='CONCENTRATION'):
    with path.open('wb') as f:
        for step in (1,2):
            f.write(struct.pack('<iidd16siii',step,1,float(step),float(step),label.encode().ljust(16),2,1,1))
            f.write(np.array([step,0.], dtype='<f8').tobytes())


def fixture(tmp_path, label='CONCENTRATION'):
    from pump_viewer.core import TimeUnit
    path=tmp_path/'custom.ucn'; binary(path,label)
    component=TransportComponent('solute','solute',str(path),metadata={'tdis_times':{(0,0):1.,(1,0):2.}})
    pump=NS(grid=NS(nlay=1,nrow=1,ncol=2,shape=(1,1,2)), metadata=NS(time_unit=TimeUnit.DAYS))
    return component,pump


def test_gwt_binary(tmp_path):
    c,p=fixture(tmp_path)
    with concentration_source(c,p) as src:
        assert len(src.time_axis)==2
        np.testing.assert_array_equal(src.read_frame(1), [[[2.,0.]]])


def test_wrong_header(tmp_path):
    c,p=fixture(tmp_path,'HEAD')
    with pytest.raises(TransportFileError): concentration_source(c,p)


def test_wrong_time(tmp_path):
    c,p=fixture(tmp_path)
    c.metadata['tdis_times'][(1,0)]=3.
    with pytest.raises(TransportFileError,match='TDIS'): concentration_source(c,p)


def test_real_coupled_solver(tmp_path):
    flopy=pytest.importorskip('flopy',minversion='3.12.0')
    exe=os.environ.get('PV_MF6_EXE')
    if not exe: pytest.skip('set PV_MF6_EXE')
    spec=importlib.util.spec_from_file_location('gwt_demo',Path(__file__).resolve().parents[3]/'scripts/generate_mf6_gwt_demo.py')
    module=importlib.util.module_from_spec(spec); spec.loader.exec_module(module)
    folder=tmp_path/'plume'
    sim=module.build_case(folder,exe)
    ok,log=sim.run_simulation(silent=True,report=True)
    assert ok,'\n'.join(log)
    from pump_viewer.io.modflow import load_modflow_project
    from pump_viewer.io.mt3dms import component_dataset
    from pump_viewer.qc import field_validity
    from pump_viewer.analysis.timeseries import cell_time_series
    with __import__('contextlib').ExitStack() as stack:
        flow=load_modflow_project(folder/'mfsim.nam'); stack.callback(flow.close)
        inv=getattr(flow.metadata,'gwt_inventory',None)
        assert inv is not None,flow.metadata.warnings
        ds=component_dataset(flow,inv.components[0]); stack.callback(ds.close)
        ref=flopy.utils.HeadFile(str(folder/'solute.ucn'),text='CONCENTRATION',precision='double'); stack.callback(ref.close)
        assert ds.grid.shape==(2,10,20)
        assert len(ds.heads.time_axis)==20
        for i,key in enumerate(ref.get_kstpkper()):
            frame=ds.get_heads(i)
            np.testing.assert_array_equal(frame,ref.get_data(kstpkper=key))
            assert not field_validity(ds,frame).valid[0,0,5]
        series=cell_time_series(ds,0,5,3,mode='concentration')
        assert series.n_valid==20 and series.values[-1]>0
        assert ds.metadata.quantity=='concentration'
