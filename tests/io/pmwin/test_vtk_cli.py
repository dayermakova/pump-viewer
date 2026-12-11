"""Headless CLI integration using the existing genuine PMWIN binary fixture."""
import os
from pathlib import Path
import subprocess
import sys
import json
import numpy as np
import pytest

pytest.importorskip('vtkmodules.vtkIOXML')
from vtkmodules.vtkIOXML import vtkXMLUnstructuredGridReader
from vtkmodules.util.numpy_support import vtk_to_numpy


def test_pmwin_vtk_cli_no_qt_and_original_float32(small, tmp_path):
    # Run a new process to detect accidental imports of Qt or rendering.
    baseline = tmp_path/'reference.npz'
    np.savez(baseline, natural_heads=np.arange(12,dtype=np.float32).reshape(2,2,3))
    output = tmp_path/'vtk-output'
    original = {p.name:p.read_bytes() for p in (small/'bas.dat',small/'discret.dat',small/'last_heads.bin')}
    root = Path(__file__).resolve().parents[3]
    env = dict(os.environ, PYTHONPATH=str(root/'src'))
    code = ('import sys; from pump_viewer.cli import main; rc=main(sys.argv[1:]); '
            'assert not any(k.startswith("PySide6") or k.startswith("vtkmodules.vtkRenderingOpenGL") '
            'for k in sys.modules); raise SystemExit(rc)')
    proc = subprocess.run([sys.executable,'-c',code,'vtk-export','--pmwin',str(small),
        '--baseline',str(baseline),'--output',str(output)], env=env, text=True, capture_output=True, timeout=60)
    assert proc.returncode == 0, proc.stdout+'\n'+proc.stderr
    result = json.loads(proc.stdout)
    assert result['frames'] == 1 and result['cells'] == 12
    r = vtkXMLUnstructuredGridReader(); r.SetFileName(str(output/'frames/model_000000.vtu')); r.Update()
    cd = r.GetOutput().GetCellData()
    heads = vtk_to_numpy(cd.GetArray('head'))
    assert heads.dtype == np.float32
    valid = vtk_to_numpy(cd.GetArray('head_valid')).astype(bool)
    np.testing.assert_array_equal(heads[valid], np.arange(12,dtype=np.float32)[valid])
    assert np.nanmax(np.abs(vtk_to_numpy(cd.GetArray('drawdown')))) == 0.
    assert all((small/name).read_bytes() == data for name,data in original.items())


def test_bad_options_rejected_before_loading(tmp_path, monkeypatch):
    import pytest
    from pump_viewer import vtk_cli
    from pump_viewer.ui import model
    def forbidden(*args, **kwargs):
        pytest.fail('Model loading must not occur')
    monkeypatch.setattr(model,'open_scenario',forbidden)
    for options in (['--stride','0'],['--totim','nan'],['--index','-1'],['--index','0','--totim','1'],['--hdry','inf']):
        with pytest.raises(SystemExit) as exc:
            vtk_cli.main(['--pmwin','missing','--output',str(tmp_path/'output'),*options])
        assert exc.value.code==2


@pytest.mark.parametrize('explicit',[False,True])
def test_pmwin_unknown_hdry_safety(small,tmp_path,monkeypatch,explicit):
    from pump_viewer.vtk_cli import main
    from pump_viewer.ui.model import open_scenario
    monkeypatch.delenv('PV_PMWIN_PROFILE',raising=False)
    # Real binary Float32 HEAD: overwrite one active cell, leave file format intact.
    path = small/'last_heads.bin'
    with path.open('r+b') as f:
        f.seek(44+4); f.write(np.float32(-1e30).astype('<f4').tobytes())
    baseline = tmp_path/'reference.npz'
    np.savez(baseline, natural_heads=np.full((2,2,3),20.,dtype=np.float32))
    output = tmp_path/'export'
    args = ['--pmwin',str(small),'--baseline',str(baseline),'--output',str(output)]
    if explicit: args.append('--hdry=-1e30')
    assert main(args) == 0
    meta = json.loads((output/'metadata.json').read_text())
    assert meta['hdry'] == (-1e30 if explicit else None)
    reader = vtkXMLUnstructuredGridReader(); reader.SetFileName(str(output/'frames/model_000000.vtu')); reader.Update()
    cd = reader.GetOutput().GetCellData()
    def a(name): return vtk_to_numpy(cd.GetArray(name))
    assert a('head_valid')[1] == a('drawdown_valid')[1] == 0
    assert a('dry')[1] == int(explicit)
    assert a('missing')[1] == int(not explicit)
    assert np.isnan(a('head')[1]) and np.isnan(a('drawdown')[1])
    assert np.nanmax(np.abs(a('drawdown'))) < 100.
    # Check via separate CLI invocation with same independently supplied marker.
    root = Path(__file__).resolve().parents[3]
    cmd = [sys.executable,str(root/'scripts/check_vtk_acceptance.py'),'--pmwin',str(small),'--baseline',str(baseline),'--pvd',str(output/'model.pvd')]
    if explicit: cmd.append('--hdry=-1e30')
    proc = subprocess.run(cmd,env=dict(os.environ,PYTHONPATH=str(root/'src')),capture_output=True,text=True,timeout=60)
    assert proc.returncode == 0, proc.stdout+proc.stderr
