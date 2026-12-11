"""Focused numerical VTK round trips; small asymmetric fixtures, no rendering."""
import json
import shutil
from threading import Event
import xml.etree.ElementTree as ET

import numpy as np
import pytest

pytest.importorskip('vtkmodules.vtkIOXML')
from vtkmodules.util.numpy_support import vtk_to_numpy
from vtkmodules.vtkIOXML import vtkXMLUnstructuredGridReader
from vtkmodules.vtkCommonDataModel import VTK_HEXAHEDRON

from pump_viewer.core import (ArrayHeadSource, BoundaryConditions, GridTransform,
    ModelDataset, ModelMetadata, StructuredGrid, TimeAxis, TimePoint, TimeUnit)
from pump_viewer.analysis import BaselineMapping, DrawdownService
from pump_viewer.analysis.work import Cancelled
from pump_viewer.ui.model import load_baseline
from pump_viewer.export.vtk_geometry import build_vtk_geometry
from pump_viewer.export.vtk_spec import VTKExportSpec, VTKTimeSelection, resolve_export_times
from pump_viewer.export.vtk_timeseries import export_vtk_timeseries


@pytest.fixture
def model():
    g = StructuredGrid(2, 2, 3, [1., 2., 4.], [3., 5.],
        np.array([[30.,31.,32.],[27.,28.,29.]]),
        np.array([[[20.,19.,18.],[17.,16.,15.]],[[10.,11.,12.],[13.,14.,14.]]]))
    axis = TimeAxis(tuple(TimePoint(i,0,t,t,i) for i,t in enumerate((.5, 2., 7.25))), TimeUnit.DAYS)
    frames = np.arange(36., dtype=np.float64).reshape(3,*g.shape) + 10.
    frames[1,0,0,1] = -1.e30
    frames[2,0,1,1] = -999.99
    frames[2,1,1,1] = np.nan
    ib = np.ones(g.shape, dtype=np.int32)
    ib[0,0,0] = -1; ib[1,0,0] = 0
    return ModelDataset(g, GridTransform(g, 150., 200., 31., 'EPSG:3763'), BoundaryConditions(ib),
        ArrayHeadSource(frames, axis), ModelMetadata('synthetic', 'synthetic', 'm', TimeUnit.DAYS,
            hdry=-1.e30, hnoflo=-999.99, starting_heads=frames[0].copy()))


def read_vtu(path):
    r = vtkXMLUnstructuredGridReader(); r.SetFileName(str(path)); r.Update()
    assert r.GetErrorCode() == 0
    # Keep an independent VTK reference after reader goes out of scope.
    return r.GetOutput()


def cell_array(mesh, name):
    return vtk_to_numpy(mesh.GetCellData().GetArray(name))


@pytest.mark.parametrize('north,west', [(True,True),(True,False),(False,True),(False,False)])
def test_exact_geometry_orientation_and_ids(model, north, west):
    model.transform.row_zero_north = north; model.transform.col_zero_west = west
    geom = build_vtk_geometry(model)
    mesh = geom.mesh
    assert mesh.GetNumberOfCells() == 12
    assert mesh.GetNumberOfPoints() < 12*8  # exact coincident interface vertices shared
    np.testing.assert_array_equal(geom.cell_ids, np.arange(12))
    for index in range(12):
        k,i,j = (int(x) for x in np.unravel_index(index, model.grid.shape))
        assert mesh.GetCellType(index) == VTK_HEXAHEDRON
        cell = mesh.GetCell(index)
        corners = [model.transform.model_to_world(*c) for c in model.transform.cell_corners(i,j)]
        bottom, top = model.grid.layer_bottom(k)[i,j], model.grid.layer_top(k)[i,j]
        expected = np.array([(*c,z) for z in (bottom,top) for c in corners])
        points = np.array([cell.GetPoints().GetPoint(n) for n in range(8)])
        np.testing.assert_allclose(points, expected, rtol=0, atol=1e-12)
        # Positive right-handed orientation and physical rectangular volume.
        vol = np.linalg.det(np.stack([points[1]-points[0],points[3]-points[0],points[4]-points[0]]))
        assert vol == pytest.approx(model.grid.delr[j]*model.grid.delc[i]*(top-bottom))
    subset = build_vtk_geometry(model, (2,))
    np.testing.assert_array_equal(subset.cell_ids, np.arange(6,12))
    assert subset.mesh.GetNumberOfCells() == 6


def test_pinched_lower_cell_is_not_inflated(model):
    model.grid.botm[1,1,2] = model.grid.botm[0,1,2]
    geom = build_vtk_geometry(model)
    assert geom.mesh.GetNumberOfCells() == 12
    assert geom.static_fields['geometry_valid'][-1] == 0
    assert geom.static_fields['top_elevation'][-1] == geom.static_fields['bottom_elevation'][-1]
    model.grid.botm[1,1,2] += 1
    with pytest.raises(ValueError, match='increase downward'):
        build_vtk_geometry(model)


@pytest.mark.parametrize('encoding,compression', [('binary','zlib'),('binary','none'),('ascii','none')])
def test_roundtrip_fields_and_times(model, tmp_path, encoding, compression):
    base = load_baseline(model, '@first-saved')
    mapping = BaselineMapping(steady_baseline_index=0)
    spec = VTKExportSpec(tmp_path/'result', ('head','drawdown'), encoding=encoding, compression=compression)
    result = export_vtk_timeseries(model, spec, baseline=base, mapping=mapping)
    assert result.frame_count == 3 and result.cell_count == 12
    # Move the collection before opening; relative references must remain valid.
    target = tmp_path/'moved'; shutil.move(result.directory, target)
    rows = ET.parse(target/'model.pvd').findall('./Collection/DataSet')
    assert [float(row.get('timestep')) for row in rows] == [.5,2.,7.25]
    meta = json.loads((target/'metadata.json').read_text())
    assert meta['drawdown_reference']['kind'] == 'first_saved'
    assert meta['drawdown_reference']['totim'] == .5
    assert meta['drawdown_reference']['natural_background_verified'] is False
    assert meta['coordinates']['crs'] == 'EPSG:3763'
    for i, row in enumerate(rows):
        mesh = read_vtu(target/row.get('file'))
        assert mesh.GetNumberOfCells() == 12
        assert mesh.GetPointData().GetNumberOfArrays() == 0
        np.testing.assert_array_equal(cell_array(mesh, 'cell_id'), np.arange(12))
        assert cell_array(mesh, 'active')[0] == 1 and cell_array(mesh, 'constant_head')[0] == 1
        assert cell_array(mesh, 'inactive')[6] == 1 and cell_array(mesh, 'head_valid')[6] == 0
        assert np.isnan(cell_array(mesh, 'head')[6])
        expected = DrawdownService().calculate(model, base, mapping, i).filled(np.nan).ravel()
        np.testing.assert_array_equal(cell_array(mesh, 'drawdown'), expected)
        np.testing.assert_array_equal(cell_array(mesh, 'drawdown_valid'), np.isfinite(expected))
        np.testing.assert_array_equal(cell_array(mesh, 'head')[cell_array(mesh, 'head_valid').astype(bool)],
            model.get_heads(i).ravel()[cell_array(mesh, 'head_valid').astype(bool)])
        fd = mesh.GetFieldData()
        assert fd.GetArray('totim').GetTuple1(0) == float(row.get('timestep'))
        assert fd.GetAbstractArray('reference_kind').GetValue(0) == 'first_saved'
        if i == 0:
            assert np.nanmax(np.abs(cell_array(mesh, 'drawdown'))) == 0.
        if i == 1:
            assert cell_array(mesh, 'dry')[1] == 1 and np.isnan(cell_array(mesh, 'head')[1])
        if i == 2:
            assert cell_array(mesh, 'missing')[4] == 1 and cell_array(mesh, 'missing')[10] == 1


def test_external_reference_and_subset(model, tmp_path):
    baseline_path = tmp_path/'baseline.npz'
    np.savez(baseline_path, natural_heads=model.get_heads(0)+3.)
    base = load_baseline(model, baseline_path)
    mapping = BaselineMapping(steady_baseline_index=0)
    spec = VTKExportSpec(tmp_path/'subset', ('head','drawdown'), VTKTimeSelection(.5,7.25,2), (2,))
    r = export_vtk_timeseries(model, spec, baseline=base, mapping=mapping)
    m = json.loads(r.metadata.read_text())
    assert r.frame_count == 2 and r.cell_count == 6
    assert m['drawdown_reference']['kind'] == 'external' and m['drawdown_reference']['totim'] is None
    mesh = read_vtu(r.directory/'frames/model_000000.vtu')
    np.testing.assert_array_equal(cell_array(mesh, 'cell_id'), np.arange(6,12))
    assert np.nanmax(cell_array(mesh, 'drawdown')) == 3.
    assert mesh.GetFieldData().GetArray('reference_totim') is None


def test_mf6_domain_not_confused_with_ibound(model, tmp_path):
    domain = np.ones(model.grid.shape, np.int32)
    domain[0,0,0] = -1; domain[1,0,0] = 0
    model.metadata.source_format = 'mf6'; model.metadata.idomain = domain
    model.boundaries = BoundaryConditions((domain>0).astype(np.int32))
    r = export_vtk_timeseries(model, VTKExportSpec(tmp_path/'mf6', times=VTKTimeSelection(single_totim=2.)))
    mesh = read_vtu(r.directory/'frames/model_000000.vtu')
    np.testing.assert_array_equal(cell_array(mesh,'idomain'), domain.ravel())
    assert mesh.GetCellData().GetArray('ibound') is None
    assert mesh.GetCellData().GetArray('constant_head') is None
    assert cell_array(mesh,'active')[0] == 0 and np.isnan(cell_array(mesh,'head')[0])


def test_time_selection_rejects_ambiguous_and_invalid(model):
    axis = model.heads.time_axis
    assert resolve_export_times(axis, VTKTimeSelection(.5,7.25,2)) == (0,2)
    assert resolve_export_times(axis, VTKTimeSelection(single_totim=2.)) == (1,)
    for selection in (VTKTimeSelection(single_totim=1.), VTKTimeSelection(stride=0),
                      VTKTimeSelection(4.,3.), VTKTimeSelection(-1.,2.)):
        with pytest.raises(ValueError):
            resolve_export_times(axis, selection)
    duplicate = TimeAxis((TimePoint(0,0,1.,1.,0),TimePoint(1,0,1.,1.,1)), TimeUnit.DAYS)
    with pytest.raises(ValueError, match='unique'):
        resolve_export_times(duplicate, VTKTimeSelection())


def test_no_reference_and_no_overwrite(model, tmp_path):
    destination = tmp_path/'result'
    with pytest.raises(ValueError, match='reference'):
        export_vtk_timeseries(model, VTKExportSpec(destination, ('drawdown',)))
    destination.mkdir(); (destination/'keep').write_text('unchanged')
    with pytest.raises(FileExistsError):
        export_vtk_timeseries(model, VTKExportSpec(destination))
    assert (destination/'keep').read_text() == 'unchanged'


def test_cancel_and_writer_failure_are_transactional(model, tmp_path, monkeypatch):
    import pump_viewer.export.vtk_timeseries as module
    destination = tmp_path/'result'; cancel = Event()
    def progress(p):
        if p.completed == 1:
            cancel.set()
    with pytest.raises(Cancelled):
        export_vtk_timeseries(model, VTKExportSpec(destination), progress=progress, cancel=cancel)
    assert not destination.exists() and not list(tmp_path.iterdir())
    original = module.write_vtu_frame
    def fail_second(mesh, filename, **kwargs):
        if filename.name == 'model_000001.vtu':
            filename.write_bytes(b'partial')
            raise OSError('injected write failure')
        return original(mesh, filename, **kwargs)
    monkeypatch.setattr(module, 'write_vtu_frame', fail_second)
    with pytest.raises(OSError, match='injected'):
        export_vtk_timeseries(model, VTKExportSpec(destination))
    assert not destination.exists() and not list(tmp_path.iterdir())


def test_publication_race_does_not_replace_empty_directory(model, tmp_path):
    destination = tmp_path/'result'
    def progress(p):
        if p.stage.startswith('Publishing'):
            destination.mkdir()
    with pytest.raises(OSError):
        export_vtk_timeseries(model, VTKExportSpec(destination), progress=progress)
    assert destination.is_dir() and not list(destination.iterdir())
    assert list(tmp_path.iterdir()) == [destination]


def test_changed_source_refuses_publication(model, tmp_path):
    original = tmp_path/'source.bin'; original.write_bytes(b'original')
    model.metadata.source_files = (str(original),)
    destination = tmp_path/'result'
    def progress(p):
        if p.completed == 1:
            original.write_bytes(b'changed source')
    with pytest.raises(ValueError, match='changed during export'):
        export_vtk_timeseries(model, VTKExportSpec(destination), progress=progress)
    assert not destination.exists() and list(tmp_path.iterdir()) == [original]


@pytest.mark.parametrize('token,kind,expected_totim', [
    ('@saved:1:2.0','saved_time',2.), ('@steady:1:2.0','steady_period',2.), ('@strt','strt',None)])
def test_selected_reference_provenance(model, tmp_path, token, kind, expected_totim):
    model.metadata.steady_periods = (0,)
    base = load_baseline(model, token)
    mapping = BaselineMapping(steady_baseline_index=0)
    spec = VTKExportSpec(tmp_path/'reference', ('head','drawdown'),
        VTKTimeSelection(single_totim=2. if expected_totim is not None else .5))
    r = export_vtk_timeseries(model, spec, baseline=base, mapping=mapping)
    meta = json.loads(r.metadata.read_text())['drawdown_reference']
    assert meta['kind'] == kind and meta['totim'] == expected_totim
    mesh = read_vtu(r.directory/'frames/model_000000.vtu')
    assert np.nanmax(np.abs(cell_array(mesh,'drawdown'))) == 0.


def test_source_identity_captured_before_export(model, tmp_path):
    from pump_viewer.core.source_identity import snapshot
    path = tmp_path/'input.bin'; path.write_bytes(b'old')
    model.metadata.vtk_source_identity = snapshot([path])
    path.write_bytes(b'new')
    with pytest.raises(ValueError, match='changed'):
        export_vtk_timeseries(model, VTKExportSpec(tmp_path/'result'))
    assert not (tmp_path/'result').exists()


def test_interrupt_after_rename_is_committed(model, tmp_path, monkeypatch):
    import pump_viewer.export.vtk_timeseries as module
    publish = module._publish_directory
    def interrupted(source, dest):
        publish(source, dest)
        raise KeyboardInterrupt()
    monkeypatch.setattr(module, '_publish_directory', interrupted)
    result=export_vtk_timeseries(model, VTKExportSpec(tmp_path/'result', times=VTKTimeSelection(single_index=0)))
    assert result.pvd.is_file() and result.frame_count == 1
    assert list(tmp_path.iterdir()) == [result.directory]


def test_positive_idomain_and_time_value(model, tmp_path):
    raw=np.full(model.grid.shape,2,dtype=np.int32)
    model.metadata.source_format='mf6'; model.metadata.idomain=raw
    model.boundaries=BoundaryConditions(np.ones(model.grid.shape,dtype=np.int32))
    result=export_vtk_timeseries(model, VTKExportSpec(tmp_path/'output',times=VTKTimeSelection(single_index=1)))
    mesh=read_vtu(result.directory/'frames/model_000000.vtu')
    np.testing.assert_array_equal(cell_array(mesh,'idomain'),raw.ravel())
    assert mesh.GetFieldData().GetArray('TimeValue').GetValue(0)==2.


def test_masked_reference_is_preserved(model):
    original=model.get_heads
    mask=np.zeros(model.grid.shape,bool); mask[0,0,1]=True
    model.get_heads=lambda i: np.ma.array(original(i),mask=mask)
    base=load_baseline(model,'@first-saved')
    from pump_viewer.export.vtk_fields import capture_drawdown_reference
    ref=capture_drawdown_reference(model,base,BaselineMapping(steady_baseline_index=0),(0,))
    assert not ref.valid[0,0,1]


def test_unknown_hdry_export_and_independent_acceptance(model, tmp_path):
    import importlib.util
    from pathlib import Path
    from vtkmodules.vtkIOXML import vtkXMLUnstructuredGridWriter
    model.metadata.hdry = None
    base = load_baseline(model, '@first-saved')
    spec = VTKExportSpec(tmp_path/'unknown', ('head','drawdown'))
    result = export_vtk_timeseries(model, spec, baseline=base, mapping=BaselineMapping(steady_baseline_index=0))
    meta = json.loads(result.metadata.read_text())
    assert meta['hdry'] is None and meta['extreme_head_limit'] == 1e20
    path = result.directory/'frames/model_000001.vtu'
    mesh = read_vtu(path)
    for key in ('head_valid','dry','drawdown_valid'):
        assert cell_array(mesh,key)[1] == 0
    assert cell_array(mesh,'missing')[1] == 1
    assert np.isnan(cell_array(mesh,'head')[1]) and np.isnan(cell_array(mesh,'drawdown')[1])
    assert model.get_heads(1)[0,0,1] == -1e30
    loader = importlib.util.spec_from_file_location('vtk_acceptance', Path(__file__).resolve().parents[2]/'scripts/check_vtk_acceptance.py')
    checker = importlib.util.module_from_spec(loader); loader.loader.exec_module(checker)
    assert checker.verify(result.pvd, model, base) == 3
    # Recreate an old unsafe export: the independent guard must reject it
    # before an assertion against the shared HeadValidity implementation.
    cd = mesh.GetCellData()
    cd.GetArray('head').SetTuple1(1,-1e30)
    cd.GetArray('head_valid').SetTuple1(1,1)
    writer = vtkXMLUnstructuredGridWriter(); writer.SetFileName(str(path)); writer.SetInputData(mesh)
    assert writer.Write() == 1
    with pytest.raises(ValueError, match=r'valid head.*>= 1e20'):
        checker.verify(result.pvd, model, base)
    # Also detect a corrupted output where the source head is ordinary.
    cd.GetArray('head').SetTuple1(1,float('nan'))
    cd.GetArray('head_valid').SetTuple1(1,0)
    cd.GetArray('head').SetTuple1(2,1e20)
    assert writer.Write() == 1
    with pytest.raises(ValueError, match=r'Exported head: valid head.*>= 1e20'):
        checker.verify(result.pvd, model, base)


def test_export_hdry_override_is_local_and_applies_to_reference(model, tmp_path):
    model.metadata.hdry = None
    # A finite non-extreme solver marker exercises true exact HDRY override,
    # not just the magnitude screen. Saved reference and pump share its policy.
    model.heads._frames[0,0,0,2] = -1234.
    model.heads._frames[1,0,0,2] = -1234.
    base = load_baseline(model,'@first-saved')
    spec = VTKExportSpec(tmp_path/'override', ('head','drawdown'), hdry=-1234.)
    result = export_vtk_timeseries(model,spec,baseline=base,mapping=BaselineMapping(steady_baseline_index=0))
    meta = json.loads(result.metadata.read_text())
    assert meta['hdry'] == meta['hdry_override'] == -1234.
    mesh = read_vtu(result.directory/'frames/model_000001.vtu')
    assert cell_array(mesh,'dry')[2] == 1
    assert cell_array(mesh,'head_valid')[2] == cell_array(mesh,'reference_valid')[2] == 0
    assert np.isnan(cell_array(mesh,'drawdown')[2])
    assert model.metadata.hdry is None and base.metadata.hdry is None
    assert model.get_heads(1)[0,0,2] == -1234.


@pytest.mark.parametrize('marker', [float('nan'),float('inf'),-float('inf')])
def test_export_rejects_nonfinite_hdry(model,tmp_path,marker):
    with pytest.raises(ValueError,match='HDRY must be a finite'):
        export_vtk_timeseries(model,VTKExportSpec(tmp_path/'bad',hdry=marker))
    assert not (tmp_path/'bad').exists()


def test_unknown_reference_extreme_cannot_contaminate_drawdown_only(model,tmp_path):
    model.metadata.hdry = None
    model.heads._frames[0,0,0,2] = 1e30
    base = load_baseline(model,'@first-saved')
    result = export_vtk_timeseries(model,VTKExportSpec(tmp_path/'drawdown',('drawdown',)),
        baseline=base,mapping=BaselineMapping(steady_baseline_index=0))
    mesh = read_vtu(result.directory/'frames/model_000001.vtu')
    assert mesh.GetCellData().GetArray('head') is None
    assert cell_array(mesh,'head_valid')[2] == 1
    assert cell_array(mesh,'reference_valid')[2] == cell_array(mesh,'drawdown_valid')[2] == 0
    assert np.isnan(cell_array(mesh,'reference_head')[2]) and np.isnan(cell_array(mesh,'drawdown')[2])
    assert np.nanmax(np.abs(cell_array(mesh,'drawdown'))) < 100.
