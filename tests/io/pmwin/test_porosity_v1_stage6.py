"""V1 stage 6: effective porosity. Native .POR layout is not verified -> never decoded (DEFERRED).
All porosity files here are SYNTHETIC test fixtures."""
import os
from types import SimpleNamespace
import numpy as np
import pytest
from pump_viewer.io.pmwin.porosity import (read_effective_porosity, effective_porosity, classify_porosity,
                                           inspect_native_por, origin_at, DEFAULT_POROSITY, NATIVE_DEFERRED,
                                           ORIGIN_USER, ORIGIN_PROJECT, ORIGIN_DEFAULT)
from pump_viewer.analysis.particles import ParticleTracker, ParticleSeed, _path_porosity_sources
from tests.analysis.test_particles_j import model

SHAPE = (2, 3, 4)          # nrow != ncol
MM4 = os.environ.get('PMWIN_MM4_DIR')


def _write_layers(path, layers):
    nl, nr, nc = layers.shape
    path.write_text(''.join(f'{nc} {nr}\n' + '\n'.join(' '.join(f'{v:.6g}' for v in row) for row in lay) + '\n'
                            for lay in layers))
    return path


def _field():
    f = np.empty(SHAPE)
    f[0] = np.arange(12).reshape(3, 4) * 0.01 + 0.10     # 0.10 .. 0.21, row-major
    f[1] = 0.30 + np.arange(12).reshape(3, 4) * 0.02     # different per layer
    return f


# 1 / 2 native .POR: never decoded; structure report only ---------------------------
def test_native_por_not_decoded_structure_report(tmp_path):
    raw = np.full(SHAPE, 0.25, np.float32).tobytes()
    (tmp_path / 'model.POR').write_bytes(b'HDR?' + raw)
    field, note, used = read_effective_porosity(tmp_path, SimpleNamespace(shape=SHAPE), np.ones(SHAPE, int))
    assert field is None and used is None
    assert 'DEFERRED' in note and NATIVE_DEFERRED in note
    info = inspect_native_por(tmp_path / 'model.POR', SHAPE)
    assert info['size'] == 4 + 4 * 24 and info['size_minus_float32_array'] == 4
    assert info['head_hex'].startswith('4844523f') and len(info['sha256']) == 64


# 3 / 4 / 5 text import: dimension, orientation, per-layer values -----------------------
def test_text_dimensions_orientation_layers(tmp_path):
    f = _field()
    _write_layers(tmp_path / 'effective_porosity.dat', f)
    field, note, used = read_effective_porosity(tmp_path, SimpleNamespace(shape=SHAPE), np.ones(SHAPE, int))
    assert field.shape == SHAPE and np.allclose(field, f)
    assert field[0, 0, 3] == pytest.approx(0.13) and field[0, 2, 0] == pytest.approx(0.18)   # row-major, no transpose
    assert not np.allclose(field[0], field[1])
    (tmp_path / 'effective_porosity.dat').write_text('4 3\n' + '0.1 ' * 12)                    # 1 layer only
    assert read_effective_porosity(tmp_path, SimpleNamespace(shape=SHAPE), np.ones(SHAPE, int))[0] is None


# 6 corrupt / truncated ------------------------------------------------------------------
def test_corrupt_and_truncated_text(tmp_path):
    f = _field()
    p = _write_layers(tmp_path / 'effective_porosity.dat', f)
    p.write_text(p.read_text()[:-20])
    field, note, _ = read_effective_porosity(tmp_path, SimpleNamespace(shape=SHAPE), np.ones(SHAPE, int))
    assert field is None and 'Cannot read' in note
    p.write_bytes(b'\x00\xff\x10garbage')
    assert read_effective_porosity(tmp_path, SimpleNamespace(shape=SHAPE), np.ones(SHAPE, int))[0] is None


# 7 invalid values: kept raw, masked, not clipped, no /100 -----------------------------------
def test_invalid_values_kept_and_masked(tmp_path):
    f = _field()
    f[0, 0, 0], f[0, 0, 1], f[0, 0, 2], f[0, 1, 0] = 0.0, -0.1, 25.0, np.nan
    f[1, 2, 3] = 0.8
    _write_layers(tmp_path / 'effective_porosity.dat', f)
    ib = np.ones(SHAPE, int); ib[1, 0, 0] = 0
    field, note, _ = read_effective_porosity(tmp_path, SimpleNamespace(shape=SHAPE), ib)
    assert field[0, 0, 2] == 25.0 and field[0, 0, 1] == -0.1 and field[0, 0, 0] == 0.0   # raw, no /100, no clip
    assert np.isnan(field[0, 1, 0])
    assert '1 zero' in note and '2 suspect' in note and '1 missing' in note
    m = classify_porosity(field, ib)
    assert m['zero'][0, 0, 0] and m['suspect'][0, 0, 1] and m['suspect'][0, 0, 2] and m['missing'][0, 1, 0]
    assert m['valid'][0, 0, 3] and m['valid'][1, 2, 3] and not m['active'][1, 0, 0]
    vals, origin, label = effective_porosity(field, ib, field_source='effective_porosity.dat')
    assert vals[0, 0, 0] == vals[0, 0, 1] == vals[0, 0, 2] == vals[0, 1, 0] == DEFAULT_POROSITY
    assert origin[0, 0, 2] == ORIGIN_DEFAULT and origin[0, 0, 3] == ORIGIN_PROJECT
    assert vals[1, 2, 3] == 0.8 and vals[0, 0, 3] == pytest.approx(0.13)
    assert '4 active cells Assumed default 0.25' in label
    assert field[0, 0, 2] == 25.0 and not field.flags.writeable                                 # source untouched


# 8 / 9 / 10 priority ------------------------------------------------------------------------
def test_priority_user_project_default():
    f = _field(); ib = np.ones(SHAPE, int)
    v, o, l = effective_porosity(f, ib, override=0.3)
    assert v == 0.3 and o == ORIGIN_USER and l.startswith('User override')
    sp = np.full(SHAPE, 0.4)
    v, o, l = effective_porosity(f, ib, override=sp)
    assert np.all(v == 0.4) and np.all(o == ORIGIN_USER) and 'spatial' in l
    v, o, l = effective_porosity(f, ib, field_source='x.dat')
    assert np.allclose(v, f) and np.all(o == ORIGIN_PROJECT) and l == 'Project porosity: x.dat'
    v, o, l = effective_porosity(None, ib)
    assert v == DEFAULT_POROSITY and o == ORIGIN_DEFAULT and l.startswith('Assumed default: 0.25')
    with pytest.raises(ValueError):
        effective_porosity(f, ib, override=0.0)
    with pytest.raises(ValueError):
        effective_porosity(f, ib, override=1.5)


# 11 - 14 particles: spatial porosity, v = q / n_e, time, geometry --------------------------
def _flow(m):
    f = [np.zeros(m.grid.shape) for _ in range(3)]
    f[0][:] = 20.0            # uniform flow along +X (columns), as in the stage J tests
    return f


def test_particles_spatial_porosity_velocity_time_geometry():
    m, h = model((3, 3, 5))
    f = _flow(m); seed = ParticleSeed((1, 1, 0))
    base = ParticleTracker(m, h, f, porosity=0.25).trace(seed, 'forward')
    dbl = ParticleTracker(m, h, f, porosity=0.5).trace(seed, 'forward')
    assert len(base.cells) > 2
    assert np.array_equal(base.points, dbl.points) and base.cells == dbl.cells     # 14 same geometry
    assert dbl.travel_time == pytest.approx(2 * base.travel_time)                  # 12/13 v halves, time doubles
    # 11 spatial field: local value of the crossed cells only
    sp = np.full(m.grid.shape, 0.25); sp[1, 1, 2] = 0.5
    t_sp = ParticleTracker(m, h, f, porosity=sp).trace(seed, 'forward')
    sp2 = sp.copy(); sp2[1, 1, 2] = 0.75
    t_sp2 = ParticleTracker(m, h, f, porosity=sp2).trace(seed, 'forward')
    d1, d2 = t_sp.travel_time - base.travel_time, t_sp2.travel_time - base.travel_time
    assert d1 > 0 and d2 == pytest.approx(2 * d1)       # only that cell's local n_e changes its time, linearly
    far = np.full(m.grid.shape, 0.25); far[2, 0, 4] = 0.9                         # cell not crossed
    assert ParticleTracker(m, h, f, porosity=far).trace(seed, 'forward').travel_time == pytest.approx(base.travel_time)
    assert np.array_equal(t_sp.points, base.points)
    origin = np.full(m.grid.shape, ORIGIN_PROJECT, np.int8); origin[1, 1, 3] = ORIGIN_DEFAULT
    assert _path_porosity_sources(t_sp, origin) == ['Project porosity', 'Assumed default']
    assert _path_porosity_sources(t_sp, ORIGIN_USER) == ['User override']
    assert origin_at(origin, (1, 1, 3)) == 'Assumed default'


def test_batch_resolver_with_invalid_cells_marks_default():
    from pump_viewer.ui.particle_batch import resolve_porosity
    f = _field(); f[0, 0, 0] = 0.0
    md = SimpleNamespace(effective_porosity=f, porosity_source='Project effective porosity: p.dat')
    v, label = resolve_porosity(SimpleNamespace(metadata=md, boundaries=SimpleNamespace(ibound=np.ones(SHAPE, int))))
    assert v is not f and v[0, 0, 0] == DEFAULT_POROSITY and f[0, 0, 0] == 0.0
    assert 'Assumed default' in label


@pytest.mark.skipif(not MM4, reason='real mm4 project not configured')
def test_mm4_has_no_porosity_file_and_uses_default():
    from pump_viewer.io.pmwin.adapter import load_pmwin_project
    names = [n.lower() for n in os.listdir(MM4)]
    assert not any(n.endswith('.por') or 'porosity' in n for n in names)
    from pump_viewer.ui.particle_batch import resolve_porosity
    pump = load_pmwin_project(MM4)
    try:
        assert pump.metadata.effective_porosity is None
        assert pump.metadata.porosity_source == 'No effective-porosity file found'
        assert resolve_porosity(pump) == (0.25, 'assumed default; no readable project porosity found')
    finally:
        pump.heads.close()
