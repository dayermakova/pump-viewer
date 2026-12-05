"""V1 stage 4: MT3DMS adapter (UI-free). All UCN/BTN files here are SYNTHETIC test fixtures."""
import os
import numpy as np
import pytest
from pump_viewer.io.mt3dms import (UcnComponentSource, TransportFileError, discover_transport,
                                   read_icbund, component_dataset, RESULTS_NOT_FOUND, MODEL_UNITS)
from pump_viewer.analysis.timeseries import cell_time_series, write_series_csv
from pump_viewer.core import (ArrayHeadSource, BoundaryConditions, GridTransform, ModelDataset,
                              ModelMetadata, StructuredGrid, TimeAxis, TimePoint, TimeUnit)
from .ucn_writer import write_ucn

SHAPE = (2, 3, 4)
RECS = [(1, 1, 1, 0.5), (3, 1, 1, 2.5), (7, 2, 2, 10.0)]   # transport TOTIMs, not head TOTIMs


def frames(seed=0):
    rng = np.random.default_rng(seed)
    f = rng.uniform(0.0, 5.0, (3, *SHAPE)).astype(np.float32)
    f[:, 0, 1, 1] = 0.0                # true zero concentration (active)
    f[:, 0, 0, 0] = 1e30               # CINACT marker (inactive)
    return f


def write_btn(d, icbund):
    import flopy, warnings
    with warnings.catch_warnings():
        warnings.simplefilter('ignore')
        mf = flopy.modflow.Modflow('m', model_ws=str(d))
        flopy.modflow.ModflowDis(mf, nlay=SHAPE[0], nrow=SHAPE[1], ncol=SHAPE[2])
        mt = flopy.mt3d.Mt3dms('t', model_ws=str(d), modflowmodel=mf)
        flopy.mt3d.Mt3dBtn(mt, icbund=icbund, prsity=0.3, sconc=0., ncomp=1,
                           nlay=SHAPE[0], nrow=SHAPE[1], ncol=SHAPE[2], laycon=1)
        mt.write_input()
    return d / 't.btn'


def icbund():
    a = np.ones(SHAPE, dtype=int)
    a[0, 0, 0] = 0        # inactive
    a[1, 2, 3] = -1       # constant concentration
    return a


def flow_dataset(d, nsteps=6):
    grid = StructuredGrid(*SHAPE, np.array([10., 20., 15., 5.]), np.array([5., 10., 20.]),
                          np.full(SHAPE[1:], 200.), np.stack([np.full(SHAPE[1:], 190.), np.full(SHAPE[1:], 170.)]))
    axis = TimeAxis(tuple(TimePoint(i, 0, float(i + 1), float(i + 1), i) for i in range(nsteps)), TimeUnit.DAYS)
    heads = np.full((nsteps, *SHAPE), 185.0)
    md = ModelMetadata('synthetic', 'synthetic', 'm', TimeUnit.DAYS, source_files=(str(d / 'model.dis'),),
                       hdry=-1e30, hnoflo=-999.99)
    return ModelDataset(grid, GridTransform(grid), BoundaryConditions(np.ones(SHAPE, dtype=int)),
                        ArrayHeadSource(heads, axis), md)


# 1, 2 ----------------------------------------------------------------------
def test_read_ucn_records_match_written_values(tmp_path):
    f = frames()
    p = write_ucn(tmp_path / 'MT3D001.UCN', f, RECS)
    src = UcnComponentSource(p, SHAPE)
    assert len(src.time_axis) == 3
    assert [pt.totim for pt in src.time_axis.points] == [0.5, 2.5, 10.0]
    assert [src.ntrans(i) for i in range(3)] == [1, 3, 7]
    assert src.header_text == 'CONCENTRATION'
    for i in range(3):
        assert np.array_equal(src.read_frame(i), f[i].astype(np.float64))      # no transpose / change
        assert np.array_equal(src.read_layer(i, 1), f[i, 1].astype(np.float64))
    from flopy.utils.binaryfile import UcnFile
    ref = UcnFile(str(p))
    assert np.array_equal(src.read_frame(2), ref.get_data(totim=10.0))
    src.close()


# 3 -------------------------------------------------------------------------
def test_multiple_components_are_separate(tmp_path):
    write_ucn(tmp_path / 'MT3D001.UCN', frames(1), RECS)
    write_ucn(tmp_path / 'MT3D002.UCN', frames(2)[:2], RECS[:2])
    inv = discover_transport(tmp_path, SHAPE)
    assert [c.id for c in inv.components] == ['MT3D001', 'MT3D002']
    assert [c.species_index for c in inv.components] == [1, 2]
    assert inv.components[1].metadata['records'] == 2
    assert all(c.units == MODEL_UNITS for c in inv.components)     # never auto mg/L


# 4 -------------------------------------------------------------------------
def test_transport_time_axis_independent_of_heads(tmp_path):
    write_ucn(tmp_path / 'MT3D001.UCN', frames(), RECS)
    pump = flow_dataset(tmp_path)
    comp = discover_transport(tmp_path, SHAPE).components[0]
    ds = component_dataset(pump, comp)
    assert len(pump.heads.time_axis) == 6 and len(ds.heads.time_axis) == 3
    assert [p.totim for p in ds.heads.time_axis.points] == [0.5, 2.5, 10.0]
    assert ds.grid is pump.grid and ds.metadata.quantity == 'concentration'


# 5 -------------------------------------------------------------------------
def test_grid_mismatch_is_rejected(tmp_path):
    write_ucn(tmp_path / 'MT3D001.UCN', frames(), RECS)
    with pytest.raises(TransportFileError, match='does not match'):
        UcnComponentSource(tmp_path / 'MT3D001.UCN', (2, 3, 5))
    inv = discover_transport(tmp_path, (2, 3, 5))
    assert not inv.found and any('error' in e.status for e in inv.entries)
    assert RESULTS_NOT_FOUND in inv.messages


# 6, 7 ------------------------------------------------------------------------
def test_icbund_states_and_zero_concentration(tmp_path):
    write_ucn(tmp_path / 'MT3D001.UCN', frames(), RECS)
    write_btn(tmp_path, icbund())
    inv = discover_transport(tmp_path, SHAPE)
    assert inv.mask.known and inv.mask.counts() == dict(active=22, inactive=1, constant=1)
    pump = flow_dataset(tmp_path)
    ds = component_dataset(pump, inv.components[0])
    from pump_viewer.ui.model import compute_bundle
    b = compute_bundle(ds, None, None, 1, 0, 0)
    assert not b.valid_mask[0, 0, 0]                      # ICBUND 0 → inactive
    assert b.valid_mask[1, 2, 3]                          # constant concentration is shown
    assert b.valid_mask[0, 1, 1] and b.heads[0, 1, 1] == 0.0   # zero ≠ inactive
    assert inv.components[0].cinact == 1e30
    # MODFLOW IBOUND is not used as the transport mask
    assert np.array_equal(ds.boundaries.ibound, icbund())


# 8 -------------------------------------------------------------------------
def test_missing_btn_means_unknown_mask(tmp_path):
    write_ucn(tmp_path / 'MT3D001.UCN', frames(), RECS)
    inv = discover_transport(tmp_path, SHAPE)
    assert not inv.mask.known and 'unknown' in inv.mask.status
    assert any('ICBUND' in m for m in inv.messages)
    ds = component_dataset(flow_dataset(tmp_path), inv.components[0])
    assert 'transport mask unknown (no ICBUND)' in ds.metadata.warnings
    from pump_viewer.ui.model import compute_bundle
    b = compute_bundle(ds, None, None, 0, 0, 0)
    assert not b.valid_mask[0, 0, 0]          # only the UCN CINACT marker hides the cell
    assert b.valid_mask[1, 2, 3]


def test_icbund_shape_mismatch_blocks_mask(tmp_path):
    btn = write_btn(tmp_path, icbund())
    m = read_icbund(btn, (2, 3, 5), tmp_path / 't.nam')
    assert not m.known and 'shape mismatch' in m.status


# 9 -------------------------------------------------------------------------
@pytest.mark.parametrize('damage', ['garbage', 'truncated', 'empty'])
def test_corrupt_ucn_reports_error(tmp_path, damage):
    p = write_ucn(tmp_path / 'MT3D001.UCN', frames(), RECS)
    raw = p.read_bytes()
    p.write_bytes({'garbage': b'\x07' * 200, 'truncated': raw[:len(raw) - 30], 'empty': b''}[damage])
    with pytest.raises(TransportFileError):
        UcnComponentSource(p, SHAPE)
    inv = discover_transport(tmp_path, SHAPE)
    assert not inv.found


# 10 ------------------------------------------------------------------------
def test_no_transport_results(tmp_path):
    (tmp_path / 'x.mt3dms').write_bytes(b'\0' * 64)
    (tmp_path / 'x.nam').write_text('BAS 1 bas.dat\nDATA(BINARY) 32 mt3d.flo\n')
    inv = discover_transport(tmp_path, SHAPE)
    assert not inv.found and inv.summary() == RESULTS_NOT_FOUND
    st = {os.path.basename(e.path): e.status for e in inv.entries}
    assert st['mt3d.flo'] == 'missing' and 'not decoded' in st['x.mt3dms']


# 13 ------------------------------------------------------------------------
def test_cell_concentration_series_and_csv(tmp_path):
    f = frames()
    write_ucn(tmp_path / 'MT3D001.UCN', f, RECS)
    write_btn(tmp_path, icbund())
    inv = discover_transport(tmp_path, SHAPE)
    ds = component_dataset(flow_dataset(tmp_path), inv.components[0])
    s = cell_time_series(ds, 1, 2, 3, mode='concentration')          # constant-concentration cell
    assert list(s.times) == [0.5, 2.5, 10.0]
    assert np.allclose(s.values, f[:, 1, 2, 3].astype(float))
    assert s.n_valid == 3 and s.units == MODEL_UNITS and s.label().startswith('Concentration')
    inactive = cell_time_series(ds, 0, 0, 0, mode='concentration')
    assert inactive.n_valid == 0 and np.isnan(inactive.values).all()   # gaps, never zeros
    out = write_series_csv(tmp_path / 's.csv', inactive)
    text = open(out).read()
    assert 'concentration_model_units' in text and ',0.000000,' not in text
