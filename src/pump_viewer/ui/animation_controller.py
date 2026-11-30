"""Interactive animation controller (V1 stage 7): one timer for particles + camera.

Geometry and maths come from :mod:`pump_viewer.animation` (Qt/VTK free). The
controller only maps animation time (wall clock, frames skipped when rendering
lags) onto two batched point clouds + two batched trail meshes + one dim
reference-pathline mesh per view (actor count independent of particle count),
and moves ONLY the 3D camera. Pathlines are never re-traced here.
"""
from __future__ import annotations
import time
import numpy as np
from PySide6.QtCore import QObject, QTimer, Signal
from pump_viewer.animation import (ParticleAnimation, OrbitSpec, orbit_pose, spherical, ILLUSTRATIVE,
                                   TRAVEL_TIME, ILLUSTRATIVE_LABEL, TRAVEL_TIME_LABEL, FROZEN_LABEL)
from .particle_view import _display_xyz

PARTICLE_COLOR = '#22d3ee'     # light cyan / turquoise
TRAIL_COLOR = '#22d3ee'
REF_COLOR = '#0e7490'
ACTORS = ('anim_ref', 'anim_trails', 'anim_particles', 'anim_label')


class AnimationController(QObject):
    changed = Signal()

    def __init__(self, window, *, timer=None, clock=None):
        super().__init__(window)
        self.window = window
        self.timer = timer if timer is not None else QTimer(self)
        self.timer.setInterval(33)
        self.timer.timeout.connect(self.tick)
        self.clock = clock or time.perf_counter
        self.anim = None                # ParticleAnimation
        self.paths = ()                 # frozen reference stage-J paths
        self.reference = None           # dict(totim, time_index, label, porosity)
        self.frozen = False
        self.particles_running = False
        self._p_t0 = None; self._p_time = 0.0
        self.orbit = None; self._o_t0 = None; self._o_time = 0.0; self.orbit_running = False
        self.home_camera = None
        self.block_opacity = 0.3
        self.style = None; self.shown = []; self.n_calculated = 0; self.show_lines = True
        self.ticks = 0; self.renders = 0; self.render_seconds = 0.0
        self._ve = None; self._meshes = {}
        self.message = ''

    # -- particles -----------------------------------------------------------
    def start_particles(self, *, count=100, mode=ILLUSTRATIVE, speed=1.0, loop=True, trail_seconds=0.6,
                        frozen=False, block_opacity=0.3, style='scientific', layers=None, show_lines=True,
                        max_lines=None):
        from pump_viewer.animation import style as vs
        panel = self.window.particle_panel
        results = [r for r in panel.results if r.metadata.get('scenario') == 'pumping'] or list(panel.results)
        if not results:
            raise ValueError('No calculated pathlines: enable "Show pathlines" first (needs CBC)')
        r = results[0]
        all_paths = [p for p in r.paths if len(p.points) > 1]
        paths = [all_paths[n] for n in vs.filter_layers(all_paths, layers)]
        if not paths:
            raise ValueError('No calculated pathlines for the selected seed layer(s)')
        self.style = vs.STYLES[style]
        self.n_calculated = len(r.paths)
        self.counts = vs.pathline_counts(r.paths, layers)
        self.count_layers = sorted({vs.seed_layer(p) for p in paths}) if layers is None else sorted(layers)
        self.show_lines = bool(show_lines)
        limit = self.style.max_lines if max_lines is None else max_lines
        self.shown = vs.select_pathlines(paths, limit) if self.show_lines else []
        anim = ParticleAnimation(paths, count=count, mode=mode, speed=speed, loop=loop,
                                 trail_seconds=trail_seconds)
        if mode == TRAVEL_TIME and self.window.playback.active:
            raise ValueError('Estimated travel time is disabled while model time is playing')
        self.anim, self.paths = anim, paths
        unit = r.metadata.get('time_unit', '')
        self.reference = dict(totim=r.metadata['totim'], time_index=self.window.bundle.time_index if self.window.bundle else None,
                              unit=unit, porosity=r.metadata.get('porosity_label') or str(r.metadata.get('porosity')))
        self.frozen = bool(frozen)
        self.block_opacity = float(block_opacity)
        self._p_time = 0.0; self._p_t0 = self.clock(); self.particles_running = True
        self._ve = None
        self._apply_block_opacity()
        self.window.particle_panel.suspend_overlay(True)
        self._ensure_timer(); self.tick(); self.changed.emit()

    def label(self):
        if self.anim is None or self.reference is None:
            return ''
        ref = f'Reference TOTIM {self.reference["totim"]:g} {self.reference["unit"]}'
        if self.frozen:
            text = FROZEN_LABEL.format(totim=self.reference['totim'], unit=self.reference['unit'])
        elif self.anim.mode == TRAVEL_TIME:
            text = (f'{TRAVEL_TIME_LABEL} · {ref} · ×{self.anim.acceleration:.3g} {self.reference["unit"]}/s'
                    f' · porosity: {self.reference["porosity"]}')
        else:
            text = f'{ILLUSTRATIVE_LABEL} · {ref}'
        from pump_viewer.animation import style as vs
        seeds = '+'.join(f'L{k + 1}' for k in sorted({int(k) for k in self.anim.track_layer}))
        c = getattr(self, 'counts', None) or dict(drawable=len(self.paths), seeds=len(self.paths),
                                                    calculated=self.n_calculated)
        lines = (vs.pathline_label(len(self.shown), c['drawable'], c['seeds'], self.count_layers,
                                   c['calculated']) if self.show_lines
                 else f'reference lines hidden ({self.n_calculated} calculated)')
        return f'{text} · seeds {seeds} · {lines}'

    def pause_particles(self):
        if self.particles_running:
            self._p_time = self._anim_time(); self.particles_running = False; self.changed.emit()

    def resume_particles(self):
        if self.anim is not None and not self.particles_running:
            self._p_t0 = self.clock() - self._p_time; self.particles_running = True; self._ensure_timer(); self.changed.emit()

    def stop_particles(self, message=''):
        self.particles_running = False; self.anim = None; self.paths = (); self.reference = None
        for plot in (self.window.map_plot, self.window.block_plot):
            for name in ACTORS:
                if name in plot.actors:
                    plot.remove_actor(name, reset_camera=False, render=False)
        self._meshes = {}
        self.window.particle_panel.suspend_overlay(False)
        self._restore_block_opacity()
        self.message = message
        self._stop_timer_if_idle()
        self.window.map_plot.render(); self.window.block_plot.render()
        self.changed.emit()

    def set_show_lines(self, on, max_lines=None):
        """Show / hide the reference lines; particles keep moving (no restart)."""
        from pump_viewer.animation import style as vs
        self.show_lines = bool(on)
        if self.anim is not None:
            st = self.style or vs.STYLES['scientific']
            self.shown = vs.select_pathlines(self.paths, st.max_lines if max_lines is None else max_lines) if on else []
            self._ve = None
            self.tick()
            self.changed.emit()

    def _anim_time(self):
        return (self.clock() - self._p_t0) if self.particles_running else self._p_time

    def frame_changed(self, bundle):
        """TOTIM changed: pathlines no longer match the field unless frozen reference is explicit."""
        if self.anim is None or self.reference is None or bundle is None:
            return
        if bundle.time_index == self.reference['time_index']:
            return
        if self.anim.mode == TRAVEL_TIME:
            self.stop_particles('Estimated travel time stopped: model time changed (frozen flow field only)')
        elif not self.frozen:
            self.stop_particles(f'Particle animation stopped: TOTIM changed (pathlines were calculated at '
                                f'TOTIM {self.reference["totim"]:g} {self.reference["unit"]})')

    # -- camera orbit --------------------------------------------------------
    def make_orbit(self, *, angle=60.0, duration=12.0, elevation=35.0, clockwise=True, loop=False,
                   start=None, end=None, centre='model'):
        cam = self.window.block_plot.camera
        focal = np.asarray(self.window.block_plot.center if centre == 'model' else cam.focal_point, float)
        pos = np.asarray(cam.position if start is None else start, float)
        r, az, el0 = spherical(pos, focal)
        end_az = None if end is None else spherical(end, focal)[1]
        return OrbitSpec(tuple(focal), r, az, angle=angle, elevation=elevation, duration=duration,
                         clockwise=clockwise, loop=loop, end_azimuth=end_az, start_elevation=el0)

    def play_orbit(self, spec):
        if self.home_camera is None:
            self.home_camera = self.window.block_plot.camera_position
        self.orbit = spec; self._o_time = 0.0; self._o_t0 = self.clock(); self.orbit_running = True
        self._ensure_timer(); self.tick(); self.changed.emit()

    def pause_orbit(self):
        if self.orbit_running:
            self._o_time = self.clock() - self._o_t0; self.orbit_running = False; self.changed.emit()

    def resume_orbit(self):
        if self.orbit is not None and not self.orbit_running:
            self._o_t0 = self.clock() - self._o_time; self.orbit_running = True; self._ensure_timer(); self.changed.emit()

    def stop_orbit(self):
        self.orbit_running = False; self.orbit = None; self._stop_timer_if_idle(); self.changed.emit()

    def reset_camera(self):
        self.stop_orbit()
        if self.home_camera is not None:
            self.window.block_plot.camera_position = self.home_camera
            self.window.block_plot.render()

    def user_interaction(self, *_):
        """Manual rotation pauses the orbit (two camera controllers never fight)."""
        if self.orbit_running:
            self.pause_orbit()
            self.message = 'Camera orbit paused: manual camera interaction'
            self.changed.emit()

    # -- loop ------------------------------------------------------------------
    def _ensure_timer(self):
        if not self.timer.isActive():
            self.timer.start()

    def _stop_timer_if_idle(self):
        if not self.particles_running and not self.orbit_running and self.timer.isActive():
            self.timer.stop()

    def tick(self):
        """One combined update: camera + particles, then a single render per changed view."""
        w = self.window
        if getattr(w, '_closing', False):
            self.timer.stop(); return
        self.ticks += 1
        map_dirty = block_dirty = False
        if self.orbit is not None:
            t = (self.clock() - self._o_t0) if self.orbit_running else self._o_time
            pos, focal, up, _az = orbit_pose(self.orbit, t)
            w.block_plot.camera_position = [tuple(pos), tuple(focal), up]
            block_dirty = True
            if self.orbit_running and not self.orbit.loop and t >= self.orbit.duration:
                self.orbit_running = False; self._o_time = self.orbit.duration; self.changed.emit()
        if self.anim is not None:
            self._update_particles(self._anim_time())
            map_dirty = block_dirty = True
        t0 = time.perf_counter()
        if map_dirty:
            w.map_plot.render()
        if block_dirty:
            w.block_plot.render()
        if map_dirty or block_dirty:
            self.renders += 1; self.render_seconds += time.perf_counter() - t0
        self._stop_timer_if_idle()

    def display_points(self, physical, block):
        return _display_xyz(physical, self.window.pump, block, self.window.state.ve)

    def _update_particles(self, t):
        import pyvista as pv
        from pump_viewer.animation import style as vs
        w = self.window; ve = w.state.ve
        st = self.style or vs.STYLES['scientific']
        pos, _owner = self.anim.positions(t)
        tp, lines, age, lay = self.anim.trail_arrays(t)
        rebuild = self._ve != ve or not self._meshes
        play = self.anim.particle_layers()
        for plot, block in ((w.map_plot, False), (w.block_plot, True)):
            key = 'block' if block else 'map'
            pts = self.display_points(pos, block)
            if rebuild:
                plot.remove_actor('anim_ref', reset_camera=False, render=False)
                if self.shown:
                    ref_pts, ref_lines, cols, start = [], [], [], 0
                    for n in self.shown:
                        p = self.paths[n]
                        xyz = self.display_points(p.points, block); m = len(xyz)
                        ref_pts.append(xyz); ref_lines.append(np.r_[m, np.arange(start, start + m)]); start += m
                        cols.append(np.repeat(vs.hex_rgb(vs.layer_color(vs.seed_layer(p)))[None], m, axis=0))
                    ref = pv.PolyData(np.concatenate(ref_pts), lines=np.concatenate(ref_lines).astype(np.int64))   # no vertex squares
                    ref.point_data['rgb'] = np.concatenate(cols)
                    plot.add_mesh(ref, scalars='rgb', rgb=True, opacity=st.line_opacity, line_width=st.line_width,
                                  name='anim_ref', pickable=False, reset_camera=False, render=False,
                                  show_scalar_bar=False)
                cloud = pv.PolyData(pts)
                cloud.point_data['rgb'] = (np.stack([vs.hex_rgb(vs.layer_color(k)) for k in play])
                                           if len(play) else np.zeros((0, 3), np.uint8))
                plot.add_mesh(cloud, scalars='rgb', rgb=True, point_size=st.particle_px_1080,
                              render_points_as_spheres=True, name='anim_particles', pickable=False,
                              reset_camera=False, render=False, show_scalar_bar=False)
                trails = pv.PolyData(np.zeros((1, 3)), lines=np.zeros(0, dtype=np.int64))
                trails.point_data['rgba'] = np.zeros((1, 4), np.uint8)
                plot.add_mesh(trails, scalars='rgba', rgba=True, line_width=2.0, name='anim_trails',
                              pickable=False, reset_camera=False, render=False, show_scalar_bar=False)
                text = plot.add_text(self.label(), position='upper_left', font_size=9,
                                     color='#0b4f5c', name='anim_label')
                prop = text.GetTextProperty()          # permanent label readable on any field colour
                prop.SetBackgroundColor(1.0, 1.0, 1.0); prop.SetBackgroundOpacity(0.85); prop.SetFrame(1)
                prop.SetFrameColor(0.05, 0.45, 0.55); prop.SetBold(1)
                self._meshes[key] = (cloud, trails)
            cloud, trails = self._meshes[key]
            cloud.points = pts
            if len(tp):
                cols = np.stack([vs.hex_rgb(vs.layer_color(k)) for k in range(int(lay.max()) + 1)])[lay]
                trails.points = self.display_points(tp, block)
                trails.lines = lines
                trails.point_data['rgba'] = vs.trail_rgba(age, cols, st.trail_opacity)
            else:
                trails.points = np.zeros((1, 3)); trails.lines = np.zeros(0, dtype=np.int64)
                trails.point_data['rgba'] = np.zeros((1, 4), np.uint8)
            for m in (cloud, trails):
                m.Modified()
        self._ve = ve

    def _apply_block_opacity(self):
        lo = getattr(self.window, 'layer_opacity', None)
        for k, actor in zip(getattr(self.window, 'block_layers', range(len(self.window.block_actors))),
                            self.window.block_actors):
            actor.prop.opacity = lo[k] if lo is not None and k < len(lo) else self.block_opacity

    def block_rebuilt(self):
        """3D block re-created (cutaway / layer change): keep the animation opacity."""
        self._apply_block_opacity()

    def set_block_opacity(self, value):
        self.block_opacity = float(value)
        if self.anim is not None:
            self._apply_block_opacity(); self.window.block_plot.render()

    def _restore_block_opacity(self):
        panel = self.window.particle_panel
        op = .25 if (panel.results and panel.translucent.isChecked()) else 1.
        lo = getattr(self.window, 'layer_opacity', None)          # user per-layer opacity wins
        for k, actor in zip(getattr(self.window, 'block_layers', range(len(self.window.block_actors))),
                            self.window.block_actors):
            actor.prop.opacity = lo[k] if lo is not None and k < len(lo) else op

    def actor_count(self):
        return sum(len(p.actors) for p in (self.window.map_plot, self.window.block_plot))

    def shutdown(self):
        self.timer.stop(); self.particles_running = False; self.orbit_running = False
