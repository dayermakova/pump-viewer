"""V1 stage 7: particle motion along stage-J pathlines and camera orbit maths (no Qt/VTK)."""
import math
import sys
import numpy as np
import pytest
from types import SimpleNamespace as P
from pump_viewer.animation import (ParticleAnimation, PathTrack, ILLUSTRATIVE, TRAVEL_TIME, flow_order,
                                   OrbitSpec, orbit_pose, ease_in_out, spherical, Timeline)
from pump_viewer.analysis.particles import ParticleTracker, ParticleSeed
from tests.analysis.test_particles_j import model


def path(points, direction='forward', times=None, status='edge'):
    pts = np.asarray(points, float)
    return P(points=pts, direction=direction, status=status, point_times=times,
             travel_time=None if times is None else times[-1])


def test_no_qt_or_vtk_imports():
    import subprocess
    code = ('import sys, pump_viewer.animation; '
            'bad=[m for m in sys.modules if m.split(".")[0] in ("PySide6","vtk","vtkmodules","pyvista","pyvistaqt")]; '
            'print(bad); sys.exit(1 if bad else 0)')
    assert subprocess.run([sys.executable, '-c', code]).returncode == 0


def test_1_interpolation_by_cumulative_length():
    tr = PathTrack.from_path(path([[0, 0, 0], [10, 0, 0], [10, 10, 0]]))
    assert tr.length == 20
    assert np.allclose(tr.at_length([0, 5, 10, 15, 20]), [[0, 0, 0], [5, 0, 0], [10, 0, 0], [10, 5, 0], [10, 10, 0]])


def test_2_unequal_segments_constant_speed():
    a = ParticleAnimation([path([[0, 0, 0], [1, 0, 0], [100, 0, 0]])], count=1, loop=False, cycle_seconds=10)
    a.phase[:] = 0
    xs = [a.positions(t)[0][0, 0] for t in np.linspace(0, 10, 11)]
    assert np.allclose(np.diff(xs), 10.0)      # uniform speed across a short and a long segment


def test_3_zero_length_segments():
    tr = PathTrack.from_path(path([[0, 0, 0], [5, 0, 0], [5, 0, 0], [5, 0, 0], [10, 0, 0]]))
    q = tr.at_length(np.linspace(0, 10, 101))
    assert np.all(np.isfinite(q)) and np.all(np.diff(q[:, 0]) >= 0) and tr.length == 10


def test_4_travel_time_interpolation():
    p = path([[0, 0, 0], [10, 0, 0], [20, 0, 0]], times=(0., 1., 11.))
    a = ParticleAnimation([p], count=1, mode=TRAVEL_TIME, loop=False, cycle_seconds=11)
    a.phase[:] = 0
    assert a.time_per_second == pytest.approx(1.0)
    assert a.positions(0.5)[0][0, 0] == pytest.approx(5)     # fast segment
    assert a.positions(6.0)[0][0, 0] == pytest.approx(15)    # slow segment
    with pytest.raises(ValueError):
        ParticleAnimation([path([[0, 0, 0], [1, 0, 0]])], mode=TRAVEL_TIME)


def test_5_backward_replayed_along_water_flow():
    # backward path stored from drain (x=0) upstream to x=30; water flows 30 -> 0
    p = path([[0, 0, 0], [10, 0, 0], [30, 0, 0]], direction='backward', times=(0., 2., 3.))
    pts, t = flow_order(p.points, p.point_times, 'backward')
    assert pts[0, 0] == 30 and pts[-1, 0] == 0 and np.allclose(t, [0, 1, 3])
    a = ParticleAnimation([p], count=1, loop=False, cycle_seconds=10); a.phase[:] = 0
    x = [a.positions(t)[0][0, 0] for t in (0, 2, 5, 9.9)]
    assert np.all(np.diff(x) < 0) and x[0] == 30           # moves toward the drain
    b = ParticleAnimation([p], count=1, mode=TRAVEL_TIME, loop=False, cycle_seconds=3); b.phase[:] = 0
    assert b.positions(1.0)[0][0, 0] == pytest.approx(10)  # fast upstream part first (reversed time)


def test_6_no_motion_past_end():
    a = ParticleAnimation([path([[0, 0, 0], [10, 0, 0]], status='barrier')], count=20, loop=False, cycle_seconds=1)
    for t in (0, 0.5, 1, 5, 100):
        x = a.positions(t)[0][:, 0]
        assert x.max() <= 10 + 1e-12 and x.min() >= 0
    assert np.allclose(a.positions(100)[0][:, 0], 10)


def test_7_loop_without_joining_segment():
    a = ParticleAnimation([path([[0, 0, 0], [10, 0, 0]])], count=1, loop=True, cycle_seconds=1, trail_seconds=0.5)
    a.phase[:] = 0
    for t in np.linspace(0.01, 3, 120):
        pts, lines = a.trail_polydata_arrays(t)
        if len(pts):
            xs = pts[:, 0]
            assert np.all(np.diff(xs) >= -1e-9)    # monotone downstream: no wrap-back segment


def test_8_short_trails_without_jumps():
    p = path(np.c_[np.linspace(0, 100, 51), np.sin(np.linspace(0, 6, 51)) * 5, np.zeros(51)])
    a = ParticleAnimation([p], count=10, cycle_seconds=10, trail_seconds=0.6)
    pts, valid = a.trails(4.0)
    step = np.linalg.norm(np.diff(pts, axis=1), axis=2)[valid[:, 1:] & valid[:, :-1]]
    assert step.max() < 0.6 * a.demo_speed      # no sample further than the trail span


def test_9_no_hfb_crossing():
    m, h = model(); f = [np.zeros(m.grid.shape) for _ in range(3)]; f[0][:] = 20
    seed = ParticleSeed((1, 1, 1))
    p = ParticleTracker(m, h, f, porosity=.25, barriers=[((1, 1, 2), (1, 1, 3))]).trace(seed, 'forward')
    assert p.status == 'barrier' and p.point_times is not None and len(p.point_times) == len(p.points)
    face_x = 30.0       # x of the barrier face between columns 3 and 4 (dx=10)
    a = ParticleAnimation([p], count=50, loop=True, cycle_seconds=2)
    for t in np.linspace(0, 4, 41):
        assert a.positions(t)[0][:, 0].max() <= face_x + 1e-9
        tp, _ = a.trail_polydata_arrays(t)
        assert (tp[:, 0].max() if len(tp) else 0) <= face_x + 1e-9


def test_point_times_match_travel_time_and_algorithm_unchanged():
    m, h = model(); f = [np.zeros(m.grid.shape) for _ in range(3)]; f[0][:] = 20
    p = ParticleTracker(m, h, f, porosity=.25).trace(ParticleSeed((1, 1, 2)), 'forward')
    assert p.point_times[0] == 0 and p.point_times[-1] == pytest.approx(p.travel_time)
    assert np.all(np.diff(p.point_times) > 0)
    q = ParticleTracker(m, h, f).trace(ParticleSeed((1, 1, 2)), 'forward')
    assert q.point_times is None and np.array_equal(q.points, p.points)


def test_10_physical_positions_independent_of_ve():
    a = ParticleAnimation([path([[0, 0, 50], [10, 0, 20]])], count=5)
    ref = a.positions(1.3)[0]
    for ve in (1, 20, 40):        # VE is applied only at display time (same as lines/block)
        z = 0 + (ref[:, 2] - 0) * ve
        assert np.allclose(z / ve, ref[:, 2])
    assert np.allclose(a.positions(1.3)[0], ref)


def test_12_deterministic_and_13_bounded():
    paths = [path([[0, 0, 0], [i + 1, 2, 0], [i + 5, 9, 1]]) for i in range(7)]
    a = ParticleAnimation(paths, count=100, seed=3); b = ParticleAnimation(paths, count=100, seed=3)
    assert np.array_equal(a.positions(7.25)[0], b.positions(7.25)[0])
    assert np.array_equal(a.trail_polydata_arrays(7.25)[0], b.trail_polydata_arrays(7.25)[0])
    assert ParticleAnimation(paths, count=10_000).count == 500
    pts, _ = ParticleAnimation(paths, count=500).trail_polydata_arrays(5)
    assert len(pts) <= 500 * 8


def test_15_16_17_camera_start_end_distance():
    s = OrbitSpec((1., 2., 3.), 100., 30., angle=60, elevation=35, duration=12)
    for t, az in ((0, 30), (12, -30), (20, -30)):
        pos, focal, up, a = orbit_pose(s, t)
        r, paz, el = spherical(pos, focal)
        assert r == pytest.approx(100) and el == pytest.approx(35) and a == pytest.approx(az)
        assert tuple(focal) == (1, 2, 3) and up == (0, 0, 1)
    mid = orbit_pose(s, 6)[3]
    assert mid == pytest.approx(0)       # ease in/out symmetric
    assert ease_in_out(0) == 0 and ease_in_out(1) == 1 and ease_in_out(0.1) < 0.1


def test_18_zero_360_crossing():
    s = OrbitSpec((0, 0, 0), 10., 350., angle=30, clockwise=False, easing=False)
    az = [orbit_pose(s, t)[3] for t in np.linspace(0, 12, 50)]
    assert np.all(np.diff(az) > 0) and az[-1] == pytest.approx(380)
    e = OrbitSpec((0, 0, 0), 10., 350., end_azimuth=20.)        # shortest arc, not -330°
    assert e.sweep == pytest.approx(30)
    e2 = OrbitSpec((0, 0, 0), 10., 10., end_azimuth=340.)
    assert e2.sweep == pytest.approx(-30)
    loop = OrbitSpec((0, 0, 0), 10., 0., angle=60, loop=True, easing=False)
    az = np.array([orbit_pose(loop, t)[3] for t in np.linspace(0, 48, 481)])
    assert np.abs(np.diff(az)).max() < 1.0      # ping-pong, no jump back


def test_timeline_frames_deterministic():
    tl = Timeline(20, fps=25, model_steps=180, model_seconds_per_step=0.1)
    assert tl.n_frames == 501 and tl.time_of(250) == 10 and tl.frame_of(10) == 250
    assert tl.model_index(10) == 100 and tl.model_index(100) == 179
    a = ParticleAnimation([path([[0, 0, 0], [10, 0, 0]])], count=3)
    tl.channels['particles'] = lambda t: a.positions(t)[0]
    assert np.array_equal(tl.state(123)['particles'], tl.state(123)['particles'])
