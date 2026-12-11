#!/usr/bin/env python3
"""Strict VTK acceptance. All generated evidence stays outside the repository."""
from __future__ import annotations
import argparse
import importlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET

import numpy as np


def require(condition, message):
    if not condition:
        raise ValueError(message)


def require_safe_heads(heads, valid, label):
    values = np.asarray(heads, dtype=np.float64)
    mask = np.asarray(valid)
    require(values.shape == mask.shape, f'{label}: validity shape differs')
    require(np.all((mask == 0) | (mask == 1)), f'{label}: invalid validity flag')
    require(not np.any((mask == 1) & (~np.isfinite(values) | (np.abs(values) >= 1e20))),
            f'{label}: valid head is nonfinite or has |head| >= 1e20')


def verify(pvd, pump, baseline=None, *, hdry=None):
    from vtkmodules.vtkIOXML import vtkXMLUnstructuredGridReader
    from vtkmodules.util.numpy_support import vtk_to_numpy
    from pump_viewer.analysis.masks import HeadValidity
    root = Path(pvd).resolve().parent
    meta_path = root / 'metadata.json'
    require(not meta_path.is_symlink(), 'Metadata symlink not allowed')
    meta = json.loads(meta_path.read_text())
    require(meta['source_grid_shape'] == list(pump.grid.shape), 'Grid shape differs')
    require(hdry is None or np.isfinite(hdry), 'HDRY override must be finite')
    marker = pump.metadata.hdry if hdry is None else hdry
    require(meta['hdry'] == marker, 'HDRY differs from independently supplied model marker; pass the same confirmed override')
    entries = ET.parse(pvd).getroot().findall('./Collection/DataSet')
    require(len(entries) == len(meta['timesteps']) > 0, 'Collection count differs')
    g = pump.grid
    ids = np.concatenate([np.arange((k-1)*g.nrow*g.ncol,k*g.nrow*g.ncol) for k in meta['layers']])
    k,i,j = np.unravel_index(ids,g.shape)
    expected_top = np.concatenate([g.layer_top(l-1).ravel() for l in meta['layers']])
    expected_bottom = np.concatenate([g.layer_bottom(l-1).ravel() for l in meta['layers']])
    base = None
    if 'drawdown' in meta['fields']:
        require(baseline is not None, 'Supply independently selected reference for drawdown')
        base = baseline.get_heads(0)
        bm = HeadValidity.classify(base, baseline.boundaries.ibound, hdry=baseline.metadata.hdry if hdry is None else hdry, hnoflo=baseline.metadata.hnoflo).valid
    seen = set()
    last_time = -float('inf')
    for node, entry in zip(entries,meta['timesteps']):
        rel = node.attrib['file']
        path = (root / rel).resolve()
        require(not Path(rel).is_absolute() and path.is_relative_to(root) and path not in seen and path.is_file(), 'Invalid or duplicate VTU path')
        seen.add(path)
        index = entry['source_index']; point = pump.heads.time_axis.by_index(index)
        require(float(node.attrib['timestep']) == point.totim == entry['totim'] and point.totim > last_time and entry['file']==rel, 'Time mapping differs')
        last_time = point.totim
        reader = vtkXMLUnstructuredGridReader(); errors=[]
        reader.AddObserver('ErrorEvent', lambda *_: errors.append(True)); reader.SetFileName(str(path)); reader.Update()
        mesh = reader.GetOutput(); require(not errors and not reader.GetErrorCode() and mesh.GetNumberOfCells()==len(ids), 'Invalid VTU')
        def arr(name):
            v = mesh.GetCellData().GetArray(name); require(v is not None, f'Missing {name}'); return vtk_to_numpy(v)
        np.testing.assert_array_equal(arr('cell_id'),ids)
        np.testing.assert_allclose(arr('top_elevation'),expected_top, rtol=0,atol=1e-8)
        np.testing.assert_allclose(arr('bottom_elevation'),expected_bottom, rtol=0,atol=1e-8)
        # Check physical Z against actual exported vertices, not only exported arrays.
        points=vtk_to_numpy(mesh.GetPoints().GetData()); cells=mesh.GetCells()
        conn=vtk_to_numpy(cells.GetConnectivityArray()).reshape(-1,8)
        np.testing.assert_allclose(points[conn[:,:4],2], np.broadcast_to(expected_bottom[:,None],(len(ids),4)),rtol=0,atol=1e-8)
        np.testing.assert_allclose(points[conn[:,4:],2], np.broadcast_to(expected_top[:,None],(len(ids),4)),rtol=0,atol=1e-8)
        h=pump.get_heads(index); masks=HeadValidity.classify(h,pump.boundaries.ibound,hdry=marker,hnoflo=pump.metadata.hnoflo)
        m=masks.valid
        head_valid = arr('head_valid')
        require_safe_heads(np.asarray(np.ma.getdata(h)).ravel()[ids], head_valid, 'Source head')
        if 'head' in meta['fields']:
            require_safe_heads(arr('head'), head_valid, 'Exported head')
        np.testing.assert_array_equal(head_valid,m.ravel()[ids])
        np.testing.assert_array_equal(arr('dry'),masks.dry.ravel()[ids])
        np.testing.assert_array_equal(arr('missing'),(masks.missing | masks.nonfinite).ravel()[ids])
        if 'head' in meta['fields']:
            np.testing.assert_allclose(arr('head'),np.where(m,np.ma.getdata(h),np.nan).ravel()[ids],rtol=1e-12,atol=1e-12,equal_nan=True)
        if base is not None:
            require_safe_heads(arr('reference_head'), arr('reference_valid'), 'Exported reference head')
            require_safe_heads(np.asarray(np.ma.getdata(base)).ravel()[ids], arr('reference_valid'), 'Source reference head')
            np.testing.assert_array_equal(arr('reference_valid'), bm.ravel()[ids])
            dd=np.asarray(np.ma.getdata(base),dtype=np.float64)-np.asarray(np.ma.getdata(h),dtype=np.float64)
            valid=m & bm & np.isfinite(dd)
            np.testing.assert_array_equal(arr('drawdown_valid'),valid.ravel()[ids])
            np.testing.assert_allclose(arr('reference_head'),np.where(bm,np.ma.getdata(base),np.nan).ravel()[ids],rtol=1e-12,atol=1e-12,equal_nan=True)
            np.testing.assert_allclose(arr('drawdown'),np.where(valid,dd,np.nan).ravel()[ids],rtol=1e-12,atol=1e-12,equal_nan=True)
    return len(entries)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    source=p.add_mutually_exclusive_group(); source.add_argument('--pmwin'); source.add_argument('--modflow')
    p.add_argument('--baseline'); p.add_argument('--hdry',type=float); p.add_argument('--pvd',type=Path)
    p.add_argument('--exe',type=Path,help='Frozen executable to smoke-test using a synthetic fixture')
    p.add_argument('--strict',action='store_true',help='Require GUI and MF6 dependencies and run target tests without skips')
    a=p.parse_args()
    if a.strict:
        for name in ('vtkmodules.vtkIOXML','flopy','PySide6','pyvista','pytestqt'):
            importlib.import_module(name)
        # No skip can satisfy this focused acceptance gate.
        import pytest
        class Gate:
            skipped=0
            def pytest_runtest_logreport(self,report):
                self.skipped += int(report.skipped)
            def pytest_collectreport(self,report):
                self.skipped += int(report.skipped)
        gate=Gate()
        rc=pytest.main(['-q','tests/export/test_vtk_core.py','tests/io/pmwin/test_vtk_cli.py','tests/ui/test_vtk_export.py','tests/analysis/test_masks.py','tests/integration/test_revision_pure.py','tests/io/mf6/test_mvp.py::test_adapter_uses_oc_and_maps_idomain'],plugins=[gate])
        require(rc==0 and gate.skipped==0,'Strict VTK tests failed or skipped')
    from pump_viewer.ui.model import open_scenario, open_modflow_scenario
    if a.pvd:
        require(bool(a.pmwin or a.modflow),'Specify source model with --pvd')
        pump,base,_=open_scenario(a.pmwin,a.baseline,hdry=a.hdry) if a.pmwin else open_modflow_scenario(a.modflow,a.baseline)
        try: count=verify(a.pvd,pump,base,hdry=a.hdry)
        finally:
            if base is not None: base.close()
            pump.close()
    else:
        require(not (a.pmwin or a.modflow),'Use --pvd when checking a supplied model')
        repo=Path(__file__).resolve().parents[1]
        with tempfile.TemporaryDirectory(prefix='pv-vtk-accept-') as tmp:
            root=Path(tmp); fixture=root/'fixture'
            subprocess.run([sys.executable,str(repo/'build/make_ci_fixture.py'),'--directory',str(fixture)],check=True)
            info=json.loads((fixture/'fixture-info.json').read_text()); output=root/'export'
            command=[str(a.exe)] if a.exe else [sys.executable,'-m','pump_viewer']
            subprocess.run(command+['vtk-export','--pmwin',info['pmwin'],'--baseline','@first-saved','--output',str(output)],check=True)
            pump,base,_=open_scenario(info['pmwin'],'@first-saved')
            try: count=verify(output/'model.pvd',pump,base)
            finally: base.close(); pump.close()
    print(f'PASS: independently verified {count} saved states')


if __name__=='__main__': main()
