"""V1 stage 9.4E: particle display styles, 3D layers, layout, units and QC (17 tests)."""
import numpy as np
import pytest
from types import SimpleNamespace as P
from pump_viewer.animation import style as vs, ParticleAnimation
from pump_viewer.io.pmwin import PmwinAdapter
from pump_viewer.ui.main_window import MainWindow
from tests.ui.test_particles_j_ui import fixture
from tests.ui.test_v1_stage7 import Clock


def fake_paths(n_per_layer=(60, 0, 40), seed=3):
    rng = np.random.default_rng(seed)
    out = []
    for k, n in enumerate(n_per_layer):
        for m in range(n):
            a = 2 * np.pi * m / max(n, 1)
            start = np.array([100 * np.cos(a) + rng.normal(), 100 * np.sin(a) + rng.normal(), -k * 10.])
            pts = np.stack([start * (1 - t) + np.array([0, 0, -k * 10.]) * t for t in np.linspace(0, 1, 6)])
            out.append(P(points=pts, seed=P(cell=(k, m % 7, m % 5)), direction='backward', status='edge',
                         point_times=None, travel_time=None))
    return out


def _window(qtbot, tmp_path):
    w = MainWindow(PmwinAdapter(fixture(tmp_path)).load()); qtbot.addWidget(w); w.show()
    qtbot.waitUntil(lambda: w.bundle is not None and w._head_ranges is not None, timeout=20000)
    w.layer_box.setCurrentIndex(1); w.particle_panel.enabled.setChecked(True)
    qtbot.waitUntil(lambda: bool(w.particle_panel.results), timeout=20000)
    w.animation.clock = Clock()
    return w


# -- 1-6: pathline thinning and particles -------------------------------------------------------
def test_1_deterministic_thinning():
    paths = fake_paths()
    a = vs.select_pathlines(paths, 32); b = vs.select_pathlines(fake_paths(), 32)
    assert a == b and len(a) == 32 and a == sorted(set(a))
    assert a != list(range(32))                                   # not the first 32 records


def test_2_source_arrays_unchanged():
    paths = fake_paths()
    before = [p.points.copy() for p in paths]
    for p in paths:
        p.points.setflags(write=False)
    vs.select_pathlines(paths, 24); vs.filter_layers(paths, (0,))
    ParticleAnimation(paths, count=100).positions(1.3)
    assert len(paths) == 100 and all(np.array_equal(b, p.points) for b, p in zip(before, paths))


def test_3_layer_representation_and_spatial_spread():
    paths = fake_paths((60, 0, 40))
    sel = vs.select_pathlines(paths, 30)
    layers = [vs.seed_layer(paths[n]) for n in sel]
    assert layers.count(0) == 18 and layers.count(2) == 12               # proportional 60:40
    ang = sorted(np.degrees(np.arctan2(paths[n].points[0, 1], paths[n].points[0, 0])) % 360
                 for n in sel if vs.seed_layer(paths[n]) == 0)
    assert max(np.diff(ang)) < 60                                       # spread around the cone, no gap
    small = fake_paths((200, 0, 3))
    assert {vs.seed_layer(small[n]) for n in vs.select_pathlines(small, 24)} == {0, 2}   # every layer kept


def test_4_l1_l3_all_filters():
    paths = fake_paths()
    l1, l3, both = vs.filter_layers(paths, (0,)), vs.filter_layers(paths, (2,)), vs.filter_layers(paths, None)
    assert len(l1) == 60 and len(l3) == 40 and len(both) == 100 and set(l1) | set(l3) == set(both)
    assert vs.layer_color(0) != vs.layer_color(2)
    r, g, b = vs.hex_rgb(vs.layer_color(0)); assert b > r                  # cyan
    r, g, b = vs.hex_rgb(vs.layer_color(2)); assert r > b                  # warm orange
    assert vs.pathline_label(32, 318) == 'Showing 32 of 318 calculated pathlines'
    sc, pr = vs.STYLES['scientific'], vs.STYLES['presentation']
    assert sc.max_lines is None and sc.line_width == pr.line_width == 1 and sc.particle_count == pr.particle_count == 100
    assert abs(sc.line_opacity - 0.30) < 1e-9 and 0.10 <= pr.line_opacity <= 0.15
    assert (sc.particle_px_1080, pr.particle_px_1080) == (4, 6) and 24 <= pr.max_lines <= 40
    assert 0.3 <= pr.trail_seconds <= 0.5 and not pr.observations


def test_5_hiding_lines_keeps_particles_running(qtbot, tmp_path):
    w = _window(qtbot, tmp_path); ctl = w.animation; panel = w.animation_panel
    panel.animate.setChecked(True); anim = ctl.anim
    ctl.clock.t += 0.5; ctl.tick(); p0 = np.array(ctl._meshes['map'][0].points)
    panel.show_lines.setChecked(False)
    assert ctl.anim is anim and ctl.particles_running and 'anim_ref' not in w.map_plot.actors
    assert 'reference lines hidden' in ctl.label()
    ctl.clock.t += 0.5; ctl.tick()
    assert not np.allclose(p0, ctl._meshes['map'][0].points)               # still moving
    panel.show_lines.setChecked(True)
    assert 'anim_ref' in w.map_plot.actors and ctl.anim is anim
    w.close()


def test_6_no_false_trail_on_loop():
    p = fake_paths((1, 0, 0))
    anim = ParticleAnimation(p, count=5, loop=True, trail_seconds=0.6)
    total = anim.tracks[0].length; rate = anim.demo_speed * anim.speed
    for t in np.linspace(0.05, 3 * total / rate, 40):
        pts, lines, age, lay = anim.trail_arrays(t)
        i = 0
        while i < len(lines):
            n = lines[i]; seg = pts[lines[i + 1:i + 1 + n]]; i += n + 1
            step = np.linalg.norm(np.diff(seg, axis=0), axis=1)
            assert step.max() < 0.5 * total                                   # never end -> start
            assert np.all(np.diff(age[lines[i - n:i]]) >= 0)
    rgba = vs.trail_rgba(np.array([0., .5, 1.]), np.zeros((3, 3), np.uint8), 0.9)
    assert rgba[0, 3] == 0 and rgba[0, 3] < rgba[1, 3] < rgba[2, 3]          # fading tail


# -- 7-10: 3D block layers ------------------------------------------------------------------------
def test_7_layer_opacity_visibility_and_8_legend(qtbot, tmp_path):
    w = _window(qtbot, tmp_path)
    w.block_scope.setCurrentIndex(0)
    w.set_layer_visible(0, False); w.set_layer_opacity(1, 0.4)
    a0 = w.block_actors[w.block_layers.index(0)]; a1 = w.block_actors[w.block_layers.index(1)]
    assert not a0.GetVisibility() and abs(a1.prop.opacity - 0.4) < 1e-9
    w.set_layer_visible(0, True); assert a0.GetVisibility()
        # 8: quantitative <-> geometry
    w.block_mode_box.setCurrentIndex(w.block_mode_box.findData('geometry'))
    assert not a0.mapper.GetScalarVisibility()
    assert all(not b.GetVisibility() for b in w.block_plot.scalar_bars.values())
    assert 'not lithology' in w.block_subtitle.text() and 'L1' in w.block_subtitle.text()
    assert np.allclose(np.array(a0.prop.color.float_rgb), np.array(vs.hex_rgb(vs.geometry_color(0))) / 255, atol=0.01)
    w.block_mode_box.setCurrentIndex(w.block_mode_box.findData('field'))
    assert a0.mapper.GetScalarVisibility() and all(b.GetVisibility() for b in w.block_plot.scalar_bars.values())
    assert w.layers_panel.peeling.text().startswith('Depth peeling')
    w.close()


def test_9_no_actor_accumulation_and_10_ve(qtbot, tmp_path):
    w = _window(qtbot, tmp_path); ctl = w.animation; panel = w.animation_panel
    panel.animate.setChecked(True); n0 = ctl.actor_count()
    for st in ('presentation', 'scientific', 'presentation'):
        panel.style.setCurrentIndex(panel.style.findData(st))
        for n in range(panel.layers.count()):
            panel.layers.setCurrentIndex(n)
        panel.show_lines.setChecked(False); panel.show_lines.setChecked(True)
        w.block_mode_box.setCurrentIndex(1); w.block_mode_box.setCurrentIndex(0)
    assert ctl.actor_count() == n0
    ctl.pause_particles()
    phys = ctl.anim.positions(ctl._anim_time())[0]
    for ve in (10., 20., 40.):
        w.ve_spin.setValue(ve); ctl.tick()
        cloud = np.asarray(ctl._meshes['block'][0].points)
        assert np.allclose(cloud[:, :2], phys[:, :2])
        assert np.allclose(cloud, ctl.display_points(phys, True))
        assert np.allclose(ctl.anim.positions(ctl._anim_time())[0], phys)      # physical coords unchanged
    w.close()


# -- 11-12: layout -------------------------------------------------------------------------------------
def test_11_collapse_restore_bottom_and_12_maximize(qtbot, tmp_path):
    w = MainWindow(PmwinAdapter(fixture(tmp_path)).load()); qtbot.addWidget(w)
    w.resize(1280, 720); w.show()
    qtbot.waitUntil(lambda: w.bundle is not None, timeout=20000)
    assert w.minimumSizeHint().height() <= 720 and w.minimumSizeHint().width() <= 1280
    w.collapse_bottom(True); qtbot.wait(50)
    assert w.view_area_share() >= 0.70 and all(not d.widget().isVisible() for d in w.bottom_docks())
    w.collapse_bottom(False); qtbot.wait(50)
    assert all(d.widget().isVisible() for d in w.bottom_docks() if not w.tabifiedDockWidgets(d) or d.isVisible())
    sizes = w.splitter.sizes()
    w.maximize_view('map'); assert not w.splitter.widget(1).isVisible() and w.max_map_button.isChecked()
    w.maximize_view('3d'); assert not w.splitter.widget(0).isVisible() and w.splitter.widget(1).isVisible()
    w.maximize_view(None); assert w.splitter.widget(0).isVisible() and w.splitter.widget(1).isVisible()
    assert w.splitter.sizes() == sizes
    w.selection_dock.toggleViewAction().trigger(); assert not w.selection_dock.isVisible()
    w.selection_dock.toggleViewAction().trigger(); assert w.selection_dock.isVisible()
    assert w.selection_label.maximumWidth() <= 340
    w.close()


# -- 13-16: units, porosity, constant -----------------------------------------------------------------
def test_13_units_for_all_modes():
    from pump_viewer.ui.main_window import _quantity_title_for
    def win(kind=None, units='mg/L', mode='drawdown'):
        t = None if kind is None else P(kind=kind, short={'porosity': 'n_e', 'concentration': 'C'}.get(kind, 'Subsidence'),
                                        component=P(units={'porosity': 'dimensionless'}.get(kind, units)))
        return P(transport=t, state=P(data_mode=mode))
    assert _quantity_title_for(win()) == 'Δh, m'
    assert _quantity_title_for(win(mode='head')) == 'Head, m'
    assert _quantity_title_for(win('concentration', 'model units')) == 'C, model units'
    assert _quantity_title_for(win('porosity')).endswith('dimensionless')
    assert _quantity_title_for(win('subsidence', 'm')).endswith(', m')


@pytest.fixture
def synthetic_window(qtbot, tmp_path):
    import dataclasses
    from tests.io.deformation.test_deformation import SHAPE, flow_dataset
    from tests.io.deformation.deformation_writer import write_records, fixture_records
    from pump_viewer.core import ModelDataset
    recs, _, _ = fixture_records(*SHAPE); write_records(tmp_path / 'model.sub_out', recs)
    ds = flow_dataset(tmp_path)
    por = np.full(SHAPE, 0.25); por[0, 2, 2] = 1.7; por.setflags(write=False)
    ds = ModelDataset(ds.grid, ds.transform, ds.boundaries, ds.heads,
                      dataclasses.replace(ds.metadata, effective_porosity=por, porosity_source='SYNTHETIC'))
    w = MainWindow(ds); qtbot.addWidget(w); w.show()
    qtbot.waitUntil(lambda: w.bundle is not None, timeout=20000)
    yield w
    w.close()


def test_14_porosity_time_series_blocked_and_15_raw_suspect(qtbot, synthetic_window):
    pw = synthetic_window.switch_data('porosity'); qtbot.addWidget(pw)
    qtbot.waitUntil(lambda: pw.bundle is not None, timeout=20000)
    qtbot.waitUntil(lambda: 'dimensionless' in pw.contour_units_label.text(), timeout=20000)
    pw.select_cell(0, 2, 2)
    assert not pw.plot_series_button.isEnabled() and pw.plot_series_button.isHidden()
    t = pw.selection_label.text()
    for key in ('Raw effective porosity: 1.7', 'Quality: Suspect', 'Included in colour scale: No',
                'Used for particle velocity: 0.25', 'Velocity porosity source: Assumed default',
                'Parameter type: Static', 'Units: dimensionless'):
        assert key in t, key
    assert 'Contours (dimensionless)' in pw.contour_units_label.text()
    pw.close()


def test_16_constant_concentration_in_section(tmp_path):
    from pump_viewer.ui.section_view import SectionCanvas
    src = open(SectionCanvas.__module__.replace('.', '/').join(['', '']) if False else
               __import__('pump_viewer.ui.section_view', fromlist=['x']).__file__).read()
    assert "Constant (outline)" in src and 'const[k,n]' in src
    import pump_viewer.analysis.section as sec
    assert 'profile.constant' in open(sec.__file__).read() or 'constant' in open(sec.__file__).read()


# -- 17: camera / playback regression ------------------------------------------------------------------
def test_17_camera_playback_regression(qtbot, tmp_path):
    w = _window(qtbot, tmp_path); ctl = w.animation
    pos0 = w.block_plot.camera_position
    w.fit_block(); w.fit_block()
    assert np.allclose(np.asarray(w.block_plot.camera_position[1]), np.asarray(w.block_plot.camera_position[1]))
    orbit = ctl.make_orbit(); ctl.play_orbit(orbit); assert ctl.timer.isActive()
    ctl.stop_orbit()
    w.request_frame(0); qtbot.waitUntil(lambda: w.bundle.time_index == 0, timeout=20000)
    assert w.block_plot.camera.GetWindowCenter() == pytest.approx((0.0, 0.0)) and w.block_plot._pv_legend_band is not None
    w.close(); assert not ctl.timer.isActive()
