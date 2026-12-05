"""V1 stage 7: animation controller / panel in the main window (CI fixture with CBC)."""
import numpy as np
import pytest
from pump_viewer.io.pmwin import PmwinAdapter
from pump_viewer.ui.main_window import MainWindow
from pump_viewer.ui.particle_view import overlay_mesh
from pump_viewer.animation import spherical
from tests.ui.test_particles_j_ui import fixture


class Clock:
    def __init__(self): self.t = 100.0
    def __call__(self): return self.t


def _window(qtbot, tmp_path):
    w = MainWindow(PmwinAdapter(fixture(tmp_path)).load()); qtbot.addWidget(w); w.show()
    qtbot.waitUntil(lambda: w.bundle is not None and w._head_ranges is not None, timeout=20000)
    w.layer_box.setCurrentIndex(1); w.particle_panel.enabled.setChecked(True)
    qtbot.waitUntil(lambda: bool(w.particle_panel.results), timeout=20000)
    w.animation.clock = Clock()
    return w


def _on_segments(points, ref):
    """Every point lies on one of the polyline segments (distance ~ 0)."""
    lines = ref.lines; segs = []; i = 0
    while i < len(lines):
        n = lines[i]; idx = lines[i + 1:i + 1 + n]; i += n + 1
        p = ref.points[idx]; segs.append((p[:-1], p[1:]))
    a = np.concatenate([s[0] for s in segs]); b = np.concatenate([s[1] for s in segs])
    for q in points:
        d = b - a; L = (d * d).sum(1); u = np.clip(((q - a) * d).sum(1) / np.where(L > 0, L, 1), 0, 1)
        assert np.min(np.linalg.norm(a + d * u[:, None] - q, axis=1)) < 1e-6 * max(1.0, np.abs(q).max())


def test_particles_batched_actors_ve_cutaway_close(qtbot, tmp_path):
    w = _window(qtbot, tmp_path); ctl = w.animation; panel = w.animation_panel
    base_actors = ctl.actor_count()
    panel.count.setCurrentText('25'); panel.animate.setChecked(True)
    assert ctl.anim is not None and ctl.particles_running
    assert 'Illustrative particle motion' in panel.label.text() and 'Reference TOTIM 12' in panel.label.text()
    n25 = ctl.actor_count()
    for name in ('anim_particles', 'anim_trails', 'anim_ref', 'anim_label'):
        assert name in w.map_plot.actors and name in w.block_plot.actors
    assert not w.map_plot.actors['particles_pumping_backward'].GetVisibility()    # dim reference lines instead
    assert all(abs(a.prop.opacity - 0.3) < 1e-9 for a in w.block_actors)
    panel.count.setCurrentText('500')
    assert ctl.anim.count == 500 and ctl.actor_count() == n25                       # 14: stable actor count
    assert n25 - base_actors == 8
    # 10/11: same display transform as the stage-J lines for VE 1/20/40, cutaway on
    w._change_cut(True)   # stage-J lines are not clipped by the cutaway, nor are particles
    assert w.state.cutaway_enabled and all(abs(a.prop.opacity - 0.3) < 1e-9 for a in w.block_actors)
    for ve in (1., 20., 40.):
        w.ve_spin.setValue(ve); ctl.clock.t += 0.37; ctl.tick()
        cloud, _ = ctl._meshes['block']
        line = overlay_mesh(w.particle_panel.results[0], 'backward', w.pump, block=True, ve=ve)
        assert np.allclose(np.sort(w.block_plot.actors['anim_ref'].mapper.dataset.points, axis=0),
                           np.sort(line.points, axis=0))
        _on_segments(np.asarray(cloud.points), w.block_plot.actors['anim_ref'].mapper.dataset)
    # 12: deterministic for the same animation time
    ctl.pause_particles(); p1 = np.array(ctl._meshes['map'][0].points); ctl.tick()
    assert np.array_equal(p1, ctl._meshes['map'][0].points)
    ctl.resume_particles()
    # 23: closing while animating stops the timer cleanly
    ctl.play_orbit(ctl.make_orbit()); assert ctl.timer.isActive()
    w.close()
    assert not ctl.timer.isActive()


def test_camera_orbit_pause_stop_reset_manual(qtbot, tmp_path):
    w = _window(qtbot, tmp_path); ctl = w.animation; clock = ctl.clock
    home = w.block_plot.camera_position
    focal = np.asarray(w.block_plot.center)
    spec = ctl.make_orbit(angle=60, duration=12, elevation=35)
    r0 = spec.distance
    el_home = spherical(w.block_plot.camera.position, focal)[2]
    ctl.play_orbit(spec)
    _, _, el = spherical(w.block_plot.camera.position, focal)
    assert el == pytest.approx(el_home, abs=1e-6)          # stage 8 / ANIM-06: no jump at Play
    clock.t += 6; ctl.tick()
    r, az, _ = spherical(w.block_plot.camera.position, focal)
    assert r == pytest.approx(r0, rel=1e-9) and np.allclose(w.block_plot.camera.focal_point, focal)
    assert az == pytest.approx(spec.start_azimuth - 30, abs=1e-6)
    ctl.pause_orbit(); clock.t += 5; ctl.tick()                            # 19: pause holds the pose
    assert spherical(w.block_plot.camera.position, focal)[1] == pytest.approx(az, abs=1e-6)
    ctl.resume_orbit(); clock.t += 100; ctl.tick()                         # 16: end, no overshoot
    assert spherical(w.block_plot.camera.position, focal)[2] == pytest.approx(35, abs=1e-6)
    assert spherical(w.block_plot.camera.position, focal)[1] == pytest.approx(spec.start_azimuth - 60, abs=1e-6)
    assert not ctl.orbit_running
    ctl.play_orbit(spec); ctl.user_interaction()                           # 20: manual camera pauses
    assert not ctl.orbit_running
    ctl.reset_camera()
    assert ctl.orbit is None and np.allclose(np.array(w.block_plot.camera_position[0]), np.array(home[0]))
    # 21: camera + particles in the same tick (one timer)
    w.animation_panel.animate.setChecked(True); ctl.play_orbit(spec)
    clock.t += 3; ctl.tick(); assert ctl.particles_running and ctl.orbit_running
    w.close()


def test_totim_change_stops_or_freezes_and_no_cbc(qtbot, tmp_path, monkeypatch):
    w = _window(qtbot, tmp_path); ctl = w.animation; panel = w.animation_panel
    import pump_viewer.analysis.particles as ap
    calls = []
    monkeypatch.setattr(ap.ParticleTracker, 'trace', lambda *a, **k: calls.append(1))
    panel.animate.setChecked(True)
    for _ in range(5):
        ctl.clock.t += 0.2; ctl.tick()
    assert not calls                                                       # 24: no tracing / CBC per frame
    ref = ctl.reference['time_index']
    other = 0 if ref != 0 else 1
    ctl.frame_changed(type('B', (), {'time_index': other})())              # 22: TOTIM change
    assert ctl.anim is None and 'TOTIM changed' in panel.status.text()
    assert not panel.animate.isChecked() and 'anim_particles' not in w.map_plot.actors
    assert w.map_plot.actors['particles_pumping_backward'].GetVisibility()
    panel.frozen.setChecked(True); panel.animate.setChecked(True)
    w.particle_panel.clear()            # what a real TOTIM change does to the Stage J panel
    ctl.frame_changed(type('B', (), {'time_index': other})())
    assert ctl.anim is not None and 'pathlines calculated at TOTIM 12' in ctl.label()
    assert all(abs(a.prop.opacity - 0.3) < 1e-9 for a in w.block_actors)   # frozen mode keeps block opacity
    # travel-time mode stops on model time change
    panel.mode.setCurrentIndex(1)
    if ctl.anim is not None and ctl.anim.mode == 'travel_time':
        ctl.frame_changed(type('B', (), {'time_index': other})())
        assert ctl.anim is None
    w.close()
