"""Optional true solver smoke tests. Never run unless executable is on PATH."""
import shutil
import numpy as np
import pytest

from pump_viewer.io.modflow import load_modflow_project


@pytest.mark.parametrize('variant,executable,external', [('mf2005', 'mf2005', False), ('mfnwt', 'mfnwt', False),
                                                 ('mf2005', 'mf2005', True)])
def test_solver_roundtrip(tmp_path, variant, executable, external):
    exe = shutil.which(executable)
    if exe is None:
        pytest.skip(f'{executable} is not installed on PATH')
    flopy = pytest.importorskip('flopy', minversion='3.12.0')
    ws = tmp_path / ('external' if external else 'basic')
    ws.mkdir()
    m = flopy.modflow.Modflow(modelname='solver', model_ws=str(ws), version=variant, exe_name=exe,
                              external_path='external_data' if external else None)
    flopy.modflow.ModflowDis(m, nlay=1, nrow=3, ncol=3, delr=[10, 20, 30], delc=[5, 10, 15],
                            top=10., botm=0., nper=1, perlen=1., nstp=1, steady=True)
    ibound = np.ones((1, 3, 3), int)
    ibound[0, :, 0] = -1
    ibound[0, :, 2] = -1
    strt = np.tile([10., 5., 0.], (3, 1))[None]
    flopy.modflow.ModflowBas(m, ibound=ibound, strt=strt)
    if variant == 'mfnwt':
        flopy.modflow.ModflowUpw(m, laytyp=1, hk=1.)
        flopy.modflow.ModflowNwt(m)
    else:
        flopy.modflow.ModflowLpf(m, laytyp=0, hk=1.)
        flopy.modflow.ModflowPcg(m)
    flopy.modflow.ModflowWel(m, stress_period_data={0: [[0, 1, 1, -0.01]]})
    flopy.modflow.ModflowOc(m, stress_period_data={(0, 0): ['save head']}, compact=True)
    m.write_input()
    success, output = m.run_model(silent=True, report=True)
    assert success, '\n'.join(output[-30:])
    dataset = load_modflow_project(ws / 'solver.nam')
    try:
        from flopy.utils import HeadFile
        with HeadFile(str(ws / 'solver.hds')) as hds:
            reference = hds.get_data(idx=0)
        np.testing.assert_allclose(dataset.get_heads(0), reference)
        assert dataset.transform.cell_center(0, 0) == (5., 22.5)
    finally:
        dataset.close()
