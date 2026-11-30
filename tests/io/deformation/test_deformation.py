"""V1 stage 5: deformation adapter. All deformation files here are SYNTHETIC fixtures."""
import os
import numpy as np
import pytest
from pump_viewer.core import (ArrayHeadSource, StructuredGrid, GridTransform, BoundaryConditions, ModelDataset,
                              ModelMetadata, TimeAxis, TimePoint, TimeUnit)
from pump_viewer.io.deformation import (discover_deformation, DeformationSource, DeformationFileError,
                                        deformation_dataset, scan_records, COMPACTION_NOT_FOUND,
                                        SUBSIDENCE_NOT_FOUND)
from tests.io.deformation.deformation_writer import write_records, fixture_records

SHAPE = (3, 7, 9)       # nlay, nrow != ncol
MM4 = os.environ.get('PMWIN_MM4_DIR')


def flow_dataset(d, nsteps=6):
    nl, nr, nc = SHAPE
    grid = StructuredGrid(nl, nr, nc, np.linspace(10, 30, nc), np.linspace(5, 20, nr),
                          np.full((nr, nc), 200.), np.stack([np.full((nr, nc), z) for z in (190., 170., 150.)]))
    axis = TimeAxis(tuple(TimePoint(i, 0, float(i + 1), float(i + 1), i) for i in range(nsteps)), TimeUnit.DAYS)
    heads = np.full((nsteps, *SHAPE), 185.0)
    md = ModelMetadata('synthetic', 'synthetic', 'm', TimeUnit.DAYS, source_files=(str(d / 'model.dis'),),
                       hdry=-1e30, hnoflo=-999.99)
    return ModelDataset(grid, GridTransform(grid), BoundaryConditions(np.ones(SHAPE, dtype=int)),
                        ArrayHeadSource(heads, axis), md)


def _write(d, name='model.sub_out', precision='single', **kw):
    recs, tc, ts = fixture_records(*SHAPE, **kw)
    write_records(d / name, recs, precision)
    return tc, ts


# 1 detect packages / outputs ------------------------------------------------
def test_detects_packages_and_outputs(tmp_path):
    (tmp_path / 'model.nam').write_text('LIST 6 model.lst\nBAS6 1 model.bas\nSUB 30 model.sub\n'
                                        'IBS 31 model.ibs\nDATA(BINARY) 40 out.bin\n')
    (tmp_path / 'model.sub').write_text('# synthetic input only\n')
    _write(tmp_path, 'out.bin')
    inv = discover_deformation(tmp_path, SHAPE)
    kinds = {e.format.split()[0]: e for e in inv.entries}
    assert kinds['SUB'].status.startswith('present') and kinds['IBS'].status == 'missing'
    assert inv.compaction is not None and inv.subsidence is not None
    assert inv.messages == []


# 2 no results -----------------------------------------------------------------
def test_no_results_only_settings_and_points(tmp_path):
    (tmp_path / 'model.nam').write_text('SUB 30 model.sub\n')
    (tmp_path / 'model.sub').write_text('# settings only\n')
    (tmp_path / 'p.compaction_observation').write_text('x\n')
    inv = discover_deformation(tmp_path, SHAPE)
    assert inv.compaction is None and inv.subsidence is None
    assert inv.message('compaction') == COMPACTION_NOT_FOUND
    assert inv.message('subsidence') == SUBSIDENCE_NOT_FOUND


# 3 binary format (single & double), exact values; 4 2-D subsidence; 9 signs ------
@pytest.mark.parametrize('precision', ['single', 'double'])
def test_binary_subsidence_exact_and_signs(tmp_path, precision):
    _, ts = _write(tmp_path, precision=precision)
    inv = discover_deformation(tmp_path, SHAPE)
    src = DeformationSource(inv.subsidence)
    assert inv.subsidence.precision == precision
    real = np.float32 if precision == 'single' else np.float64
    for t in range(3):
        raw = src.read_raw(t)
        assert raw.shape == SHAPE[1:]                          # (nrow, ncol), no transpose
        assert np.array_equal(raw, ts[t].astype(real).astype(raw.dtype))
    assert (src.read_raw(0) < 0).any()                         # negatives kept, not flagged
    assert [p.totim for p in src.time_axis.points] == [10.0, 40.0, 100.0]
    k = (src.result.records[1])
    assert k[0] == 1 and k[1] == 2                             # KSTP, KPER kept


# 5 layered compaction; 6 missing layers ---------------------------------------
def test_layered_compaction_and_missing_layers(tmp_path):
    tc, _ = _write(tmp_path)
    inv = discover_deformation(tmp_path, SHAPE)
    assert tuple(inv.compaction.layers_present) == (1, 3)
    f = DeformationSource(inv.compaction).read_frame(2)
    assert f.shape == SHAPE
    assert np.allclose(f[0], tc[(2, 1)].astype(np.float32))
    assert np.isnan(f[1]).all()                                # missing layer is NaN, not zero
    assert np.allclose(f[2], tc[(2, 3)].astype(np.float32))
    assert not np.allclose(f[0], f[2])                          # different per layer


# 7 corrupt / truncated ---------------------------------------------------------
def test_corrupt_and_truncated(tmp_path):
    _write(tmp_path)
    data = (tmp_path / 'model.sub_out').read_bytes()
    (tmp_path / 'model.sub_out').write_bytes(data[:-7])
    with pytest.raises(DeformationFileError, match='truncated'):
        scan_records(tmp_path / 'model.sub_out')
    inv = discover_deformation(tmp_path, SHAPE)
    assert inv.subsidence is None and any('truncated' in m for m in inv.messages)
    (tmp_path / 'model.sub_out').write_bytes(b'garbage' * 20)
    with pytest.raises(DeformationFileError):
        scan_records(tmp_path / 'model.sub_out')
    (tmp_path / 'model.sub_out').write_bytes(b'')
    with pytest.raises(DeformationFileError, match='empty'):
        scan_records(tmp_path / 'model.sub_out')


# 8 grid mismatch ----------------------------------------------------------------
def test_grid_mismatch(tmp_path):
    _write(tmp_path)
    inv = discover_deformation(tmp_path, (3, 9, 7))            # rows/cols swapped
    assert inv.compaction is None and inv.subsidence is None
    assert any('grid' in m.lower() or 'shape' in m.lower() for m in inv.messages)
    inv = discover_deformation(tmp_path, (2, 7, 9))            # layer 3 outside the model
    assert inv.compaction is None


# 10 m <-> mm --------------------------------------------------------------------
def test_units_mm_display_only(tmp_path):
    _, ts = _write(tmp_path)
    pump = flow_dataset(tmp_path)
    inv = discover_deformation(tmp_path, SHAPE)
    dm, dmm = deformation_dataset(pump, inv.subsidence, 'm'), deformation_dataset(pump, inv.subsidence, 'mm')
    assert dm.metadata.quantity_units == 'm' and dmm.metadata.quantity_units == 'mm'
    a, b = dm.heads.read_frame(1)[0], dmm.heads.read_frame(1)[0]
    assert np.allclose(b, a * 1000.0)
    assert np.array_equal(dmm.heads.read_raw(1), dm.heads.read_raw(1))    # source untouched
    inv2 = discover_deformation(tmp_path, SHAPE, length_unit='ft')
    with pytest.raises(ValueError):
        deformation_dataset(pump, inv2.subsidence, 'mm')


# 11 independent time axes; 15 geometry unchanged ------------------------------------
def test_own_time_axis_and_geometry(tmp_path):
    _write(tmp_path)
    pump = flow_dataset(tmp_path)
    inv = discover_deformation(tmp_path, SHAPE)
    ds = deformation_dataset(pump, inv.compaction)
    assert len(ds.heads.time_axis) == 3 and len(pump.heads.time_axis) == 6
    assert ds.grid is pump.grid and ds.transform is pump.transform
    assert inv.compaction.path in ds.metadata.source_files


# 13 series (compaction by layer, subsidence without layer) -----------------------------
def test_series(tmp_path):
    from pump_viewer.analysis.timeseries import cell_time_series, write_series_csv
    tc, ts = _write(tmp_path)
    pump = flow_dataset(tmp_path)
    inv = discover_deformation(tmp_path, SHAPE)
    c = cell_time_series(deformation_dataset(pump, inv.compaction, 'mm'), 2, 3, 4, mode='compaction')
    assert np.allclose(c.values, [tc[(t, 3)][3, 4] * 1000 for t in range(3)], rtol=1e-6)
    m = cell_time_series(deformation_dataset(pump, inv.compaction), 1, 3, 4, mode='compaction')
    assert np.isnan(m.values).all()                            # missing layer stays missing
    s = cell_time_series(deformation_dataset(pump, inv.subsidence), 0, 0, 0, mode='subsidence')
    assert (s.values < 0).all() and s.units == 'm'
    p = tmp_path / 's.csv'; write_series_csv(p, s)
    assert 'subsidence_m' in p.read_text(encoding='utf-8')


# system arrays are listed only -------------------------------------------------------
def test_interbed_system_not_mapped(tmp_path):
    recs, _, _ = fixture_records(*SHAPE)
    recs = [r if r[4] != 'LAYER COMPACTION' else r[:4] + ('SYSTM COMPACTION',) + r[5:] for r in recs]
    write_records(tmp_path / 'm.sub_out', recs)
    inv = discover_deformation(tmp_path, SHAPE)
    assert inv.compaction is None and inv.subsidence is not None
    assert 'not mapped' in inv.entries[0].status


@pytest.mark.skipif(not MM4, reason='real mm4 project not configured')
def test_mm4_has_no_deformation_results():
    inv = discover_deformation(MM4, (5, 208, 209))
    assert inv.compaction is None and inv.subsidence is None
    assert all(e.status.startswith('points only') for e in inv.entries)
