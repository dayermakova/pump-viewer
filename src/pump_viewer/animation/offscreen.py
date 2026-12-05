"""Off-screen scene for animation export (V1 stage 8): plain PyVista Plotter, no Qt.

The scene is built once (meshes, fixed colour scale, static labels) and then
updated per frame in place: cell values when the saved step changes, particle
points/trails from the Stage 7 ParticleAnimation, and the camera from the
Stage 7 orbit maths. Each frame is returned as an RGB array and streamed to an
encoder; nothing is captured from a GUI window.
"""
from __future__ import annotations
import math
import numpy as np

from .particles import ParticleAnimation, ILLUSTRATIVE, TRAVEL_TIME, ILLUSTRATIVE_LABEL, TRAVEL_TIME_LABEL, FROZEN_LABEL
from .camera import OrbitSpec, orbit_pose, orbit_progress, spherical
from . import style as vs

PARTICLE_COLOR = '#22d3ee'     # turquoise particles (stage 7 colour)
TRAIL_COLOR = '#67e8f9'
REF_COLOR = '#94a3b8'   # neutral slate: thin static lines stay behind the moving particles
TEXT = '#172535'


class OffscreenUnavailable(RuntimeError):
    pass


def check_offscreen():
    """Diagnose a missing off-screen OpenGL backend separately from export errors."""
    try:
        import pyvista as pv
        p = pv.Plotter(off_screen=True, window_size=(64, 48))
        p.add_mesh(pv.Sphere())
        img = p.screenshot(return_img=True)
        p.close()
    except Exception as exc:          # pragma: no cover - depends on the platform
        raise OffscreenUnavailable(f'No working off-screen VTK/OpenGL backend: {exc}') from exc
    if img is None or img.shape[:2] != (48, 64):
        raise OffscreenUnavailable('Off-screen VTK backend returned no image')
    return True


def _add_reference(plotter, pump, *, block=False, ve=1.0, suffix='', scale=1.0):
    """North arrow + scale bar (stage-6 geometry) with per-subplot actor names,
    so the map and 3D halves of the combined view do not replace each other's labels."""
    import pyvista as pv
    from pump_viewer.ui.scale_geometry import reference_geometry

    p0, p1, north_tip, bar = reference_geometry(pump)
    if block:
        low = float(np.min(pump.grid.botm))
        height = float(np.max(pump.grid.top) - np.min(pump.grid.botm))
        p0[2] = p1[2] = north_tip[2] = low + (1.06 * height) * ve
    vector = north_tip - p0
    plotter.add_mesh(pv.Line(p0, p1), color='#111827', line_width=5,
                     name=f'scale_bar_{suffix}', pickable=False, reset_camera=False)
    plotter.add_arrows(np.asarray([p0]), np.asarray([vector]), mag=1.0,
                       color='#111827', name=f'north_arrow_{suffix}', pickable=False)
    tip = north_tip + vector / max(float(np.linalg.norm(vector)), 1e-9) * 25.0
    plotter.add_point_labels(np.asarray([tip]), ['N'], font_size=int(round(24 * scale)), text_color='#111827',
                             shape_color='white', shape_opacity=.9, show_points=False,
                             always_visible=True, name=f'north_label_{suffix}')
    plotter.add_point_labels(np.asarray([(p0 + p1) * .5]), [f'{bar:g} m'], font_size=int(round(20 * scale)),
                             text_color='#111827', shape_color='white', shape_opacity=.9,
                             show_points=False, always_visible=True, name=f'scale_label_{suffix}')


def display_xyz(points, dataset, block, ve):
    """Model (X, Y, Z) -> world display coordinates; identical to the Stage J/7 overlay transform."""
    xyz = np.array(points, dtype=float, copy=True)
    tr = dataset.transform; low = float(dataset.grid.botm.min())
    a = math.radians(tr.rotation_deg); x, y = xyz[:, 0].copy(), xyz[:, 1].copy()
    xyz[:, 0] = tr.x_origin + x * math.cos(a) - y * math.sin(a)
    xyz[:, 1] = tr.y_origin + x * math.sin(a) + y * math.cos(a)
    xyz[:, 2] = (low + (xyz[:, 2] - low) * ve if block
                 else max(float(dataset.grid.delr.sum()), float(dataset.grid.delc.sum())) * 1e-4)
    return xyz


def default_orbit(spec, center, span, rotation_deg):
    """Stage-3 default 3D direction (rotation + 45°) at the requested elevation: no jump at frame 0."""
    if spec.camera_start is not None:
        pos, focal = np.asarray(spec.camera_start[0], float), np.asarray(spec.camera_start[1], float)
        return OrbitSpec.from_camera(pos, focal, angle=spec.orbit_angle, elevation=spec.orbit_elevation,
                                     duration=1.0, clockwise=spec.orbit_clockwise, easing=spec.orbit_easing)
    distance = span * math.sqrt(2.0 + 0.64) * 1.0
    return OrbitSpec(tuple(map(float, center)), float(distance), rotation_deg + 45.0, angle=spec.orbit_angle,
                     elevation=spec.orbit_elevation, start_elevation=spec.orbit_elevation, duration=1.0,
                     clockwise=spec.orbit_clockwise, easing=spec.orbit_easing)


def _style_text(actor, *, bold=False, size=None):
    prop = actor.GetTextProperty()
    prop.SetBackgroundColor(1, 1, 1); prop.SetBackgroundOpacity(1.0)
    prop.SetFrame(0); prop.SetBold(1 if bold else 0)
    if size:
        prop.SetFontSize(size)
    return actor


def _style_scalar_bar(bar):
    """Opaque light panel behind the colour bar so data and particles never cover the numbers."""
    bar.DrawBackgroundOn()
    bg = bar.GetBackgroundProperty(); bg.SetColor(1, 1, 1); bg.SetOpacity(1.0)
    bar.DrawFrameOn(); bar.GetFrameProperty().SetColor(0.55, 0.6, 0.66)
    bar.SetTextPad(4)
    for prop in (bar.GetTitleTextProperty(), bar.GetLabelTextProperty()):
        prop.SetColor(0.09, 0.15, 0.21); prop.SetShadow(0); prop.SetBold(0)
    return bar


class SceneRenderer:
    """Unified export template (V1 stage 9.5).

    Layout (normalised rows, top -> bottom): one title band spanning the frame (single title,
    single TOTIM), one row with the view(s), one protected legend row under each view. Legends
    live in their own renderers, so the model can never cover them; the 3D camera distance is
    fixed once from the whole orbit (safe framing), never re-fitted per frame.
    """
    TITLE_H = 0.08
    LEGEND_H = 0.15

    def __init__(self, pump, spec, *, clim, paths=(), labels=None):
        import pyvista as pv
        from pump_viewer.ui.geometry import map_grid, block_layer
        self.pump, self.spec, self.clim = pump, spec, tuple(map(float, clim))
        self.labels = labels or {}
        self.views = ('map', '3d') if spec.view == 'combined' else (spec.view,)
        ncol = len(self.views)
        self.plotter = pv.Plotter(off_screen=True, window_size=(spec.width, spec.height), shape=(3, ncol),
                                  row_weights=[self.TITLE_H, 1 - self.TITLE_H - self.LEGEND_H, self.LEGEND_H],
                                  groups=[(0, np.s_[:])], border=False)
        self.plotter.set_background(self.labels.get('background', 'white'))
        self.scale = spec.height / 1080.0               # pixel sizes are specified at 1080p
        self._step = None
        self.anim = None
        self.meshes = {}
        self.depth_peeling = None
        g = pump.grid
        self.span = max(float(np.sum(g.delr)), float(np.sum(g.delc)))
        unit = 'Δh, m' if spec.mode == 'drawdown' else 'Head, m'
        self.unit = unit
        self.paths = []
        self.shown = []
        if spec.particles and paths:
            all_paths = [p for p in paths if len(p.points) > 1]
            keep = vs.filter_layers(all_paths, spec.display_layers)
            self.paths = [all_paths[n] for n in keep]           # particles ride every calculated path
            self.n_calculated = int(self.labels.get('paths_total', len(all_paths)))
            self.counts = self.labels.get('path_counts') or dict(
                calculated=self.n_calculated, seeds=len(self.paths), drawable=len(self.paths))
            self.count_layers = (sorted(spec.display_layers) if spec.display_layers
                                 else sorted({vs.seed_layer(p) for p in self.paths}))
            if self.paths:
                self.anim = ParticleAnimation(self.paths, count=spec.particle_count, mode=spec.particle_mode,
                                              speed=spec.particle_speed, loop=True,
                                              trail_seconds=spec.trail_seconds, seed=spec.particle_seed)
                self.shown = vs.select_pathlines(self.paths, spec.max_pathlines) if spec.show_pathlines else []
        self._title()
        for col, view in enumerate(self.views):
            self.plotter.subplot(1, col)
            if view == 'map':
                mesh = map_grid(pump)
                actor = self.plotter.add_mesh(mesh, scalars='value', cmap='viridis', clim=self.clim,
                                              nan_color='lightgray', show_scalar_bar=False, name='map',
                                              reset_camera=False)
                self.meshes['map'] = [mesh]
                self._map_actor = actor
            else:
                self._block(pv, block_layer)
            _add_reference(self.plotter, pump, block=(view == '3d'), ve=spec.ve, suffix=view, scale=self.scale)
            self._view_text(view)
            if self.anim is not None:
                self._add_particles(view)
            self.plotter.subplot(2, col)
            single = ncol == 1
            if view == 'map' or (single and spec.color_mode == vs.FIELD):
                self._scalar_bar(self._map_actor if view == 'map' else self._block_actor, unit,
                                 half=single and self.anim is not None)
            elif spec.color_mode == vs.GEOMETRY:
                self._layer_legend(row=0.70 if self.anim is not None else 0.40)
            else:
                t = self.plotter.add_text('3D colours use the map scale (fixed, Δh m)' if spec.mode == 'drawdown'
                                          else '3D colours use the map scale (fixed)', position=(0.02, 0.72),
                                          viewport=True, font_size=self._px(18), color=TEXT, name='bar_note')
                _style_text(t)
            if self.anim is not None and (view == '3d' or single):
                self._particle_legend(x0=0.52 if single else 0.02)
        self._cameras()

    # -- layout pieces -----------------------------------------------------------------
    def _px(self, v):
        """VTK font size for a text whose line height is `v` px at 1080p (measured: line ≈ 1.9 × size)."""
        return max(int(round(v * self.scale / 1.9)), 6)

    def _title(self):
        s, L = self.spec, self.labels
        self.plotter.subplot(0, 0)
        quantity = ('Δh '+L['reference'] if L.get('reference') else 'Drawdown Δh') if s.mode == 'drawdown' else 'Hydraulic head'
        t = self.plotter.add_text(f'{quantity} · {L.get("model", "model")}', position=(0.02, 0.22), viewport=True,
                                  font_size=self._px(40), color=TEXT, name='title')
        _style_text(t, bold=True)

    def _view_text(self, view):
        s, L = self.spec, self.labels
        where = (f'Map · L{s.layer + 1}' if view == 'map' else
                 f'3D block · {"All layers" if s.all_layers else f"L{s.layer + 1}"} · VE ×{s.ve:g}'
                 + (' · ¼ cutaway' if s.cutaway else ''))
        t = self.plotter.add_text(where, position=(0.02, 0.93), viewport=True, font_size=self._px(24),
                                  color=TEXT, name=f'where_{view}')
        _style_text(t, bold=True)
        notes = []
        if self.anim is not None:
            seeds = '+'.join(f'L{k + 1}' for k in sorted({vs.seed_layer(p) for p in self.paths}))
            if view == 'map':
                notes.append(f'Pathlines from {seeds} seeds projected onto the L{s.layer + 1} map (plan view)')
            elif s.cutaway:
                notes.append('Pathlines are not clipped by the ¼ cutaway (projection)')
        y = 0.885
        for n, txt in enumerate(notes):
            t = self.plotter.add_text(txt, position=(0.02, y - 0.04 * n), viewport=True, font_size=self._px(19),
                                      color=TEXT, name=f'note_{view}_{n}')
            _style_text(t)

    def particle_text(self):
        s, L = self.spec, self.labels
        u = L.get('unit', '')
        if s.particle_mode == TRAVEL_TIME:
            txt = (f'{TRAVEL_TIME_LABEL} · Reference TOTIM {L.get("reference_totim", 0):g} {u}'
                   f' · ×{self.anim.acceleration:.3g} {u}/s · porosity: {L.get("porosity", "?")}')
        elif s.model_time:
            txt = FROZEN_LABEL.format(totim=L.get('reference_totim', 0), unit=u)
        else:
            txt = f'{ILLUSTRATIVE_LABEL} · Reference TOTIM {L.get("reference_totim", 0):g} {u}'
        return txt

    def _particle_legend(self, x0=0.02):
        """Particle mode / reference / seeds and the per-layer colour key (never mixed with the Δh scale)."""
        s = self.spec
        layers = sorted({vs.seed_layer(p) for p in self.paths})
        t = self.plotter.add_text(self.particle_text(), position=(x0, 0.40), viewport=True,
                                  font_size=self._px(18), color='#0e7490', name='particles_label')
        _style_text(t, bold=True)
        c = getattr(self, 'counts', None) or dict(drawable=len(self.paths), seeds=len(self.paths),
                                                    calculated=self.n_calculated)
        info = (vs.pathline_label_compact(len(self.shown), c['drawable'], c['seeds'],
                                          getattr(self, 'count_layers', None), c['calculated']) if s.show_pathlines
                else f'Reference lines hidden · {self.n_calculated} calculated pathlines')
        x = x0
        for k in layers:
            t = self.plotter.add_text(f'● L{k + 1} seeds', position=(x, 0.08), viewport=True,
                                      font_size=self._px(20), color=_darker(vs.layer_color(k), 0.85),
                                      name=f'seed_key_{k}')
            _style_text(t, bold=True); x += 0.15 if len(self.views) > 1 else 0.075
        t = self.plotter.add_text(info, position=(x + 0.01, 0.08), viewport=True, font_size=self._px(18),
                                  color=TEXT, name='pathline_count')
        _style_text(t)

    def _scalar_bar(self, actor, unit, half=False):
        """Fixed-range colour bar in its own protected legend renderer (opaque panel, ≥20 px digits)."""
        import vtk
        bar = vtk.vtkScalarBarActor()
        bar.SetLookupTable(actor.mapper.lookup_table)
        bar.SetTitle(''); bar.SetOrientationToHorizontal(); bar.SetNumberOfLabels(5)
        bar.SetLabelFormat('%.2f'); bar.UnconstrainedFontSizeOn()
        bar.GetPositionCoordinate().SetCoordinateSystemToNormalizedViewport()
        bar.GetPositionCoordinate().SetValue(0.02, 0.04)
        bar.SetWidth(0.46 if half else 0.94); bar.SetHeight(0.62); bar.SetBarRatio(0.40)
        _style_scalar_bar(bar)
        bar.SetNumberOfLabels(0); bar.DrawTickLabelsOff()      # VTK shrinks its own labels: draw ours
        bar.GetPositionCoordinate().SetValue(0.02, 0.36); bar.SetHeight(0.30); bar.SetBarRatio(0.95)
        bar.DrawBackgroundOff(); bar.DrawFrameOff()
        self.plotter.renderer.AddViewProp(bar)
        lo, hi = (float(v) for v in actor.mapper.lookup_table.GetRange())
        w = 0.46 if half else 0.94
        for n, f in enumerate(np.linspace(0.0, 1.0, 5)):
            v = lo + f * (hi - lo)
            v = 0.0 if abs(v) < 0.005 else v            # never print "-0.00"
            t = self.plotter.add_text(f'{v:.2f}', position=(0.02 + f * w, 0.06), viewport=True,
                                      font_size=self._px(30), color=TEXT, name=f'bar_tick_{id(actor)}_{n}')
            prop = t.GetTextProperty(); prop.SetBold(0); prop.SetShadow(0)
            (prop.SetJustificationToLeft if n == 0 else prop.SetJustificationToRight if n == 4
             else prop.SetJustificationToCentered)()
        t = self.plotter.add_text(f'{unit} · fixed scale over all saved times', position=(0.02, 0.74),
                                  viewport=True, font_size=self._px(20), color=TEXT, name=f'bar_title_{id(actor)}')
        _style_text(t, bold=True)
        return bar

    def _layer_legend(self, row=0.70):
        t = self.plotter.add_text('3D layers (colour = layer number, not lithology):', position=(0.02, row),
                                  viewport=True, font_size=self._px(18), color=TEXT, name='layer_legend_title')
        _style_text(t, bold=True)
        x = 0.56
        for k in self._block_layers:
            t = self.plotter.add_text(f' L{k + 1} ', position=(x, row), viewport=True, font_size=self._px(20),
                                      color=TEXT, name=f'layer_key_{k}')
            _style_text(t, bold=True)
            prop = t.GetTextProperty(); prop.SetBackgroundColor(*(vs.hex_rgb(vs.geometry_color(k)) / 255.0))
            prop.SetFrame(1); prop.SetFrameColor(0.3, 0.36, 0.42)
            x += 0.085

    def _block(self, pv, block_layer):
        s, g = self.spec, self.pump.grid
        layers = range(g.nlay) if s.all_layers else (s.layer,)
        vis = s.layer_visible
        self.meshes['3d'] = []
        self._block_layers = []
        self._block_actor = None
        for k in layers:
            if vis is not None and k < len(vis) and not vis[k]:
                continue
            mesh = block_layer(self.pump, k, s.ve, s.cutaway)
            if not mesh.n_cells:
                continue
            op = s.layer_opacity[k] if s.layer_opacity is not None and k < len(s.layer_opacity) else s.block_opacity
            if s.color_mode == vs.GEOMETRY:
                a = self.plotter.add_mesh(mesh, color=vs.geometry_color(k), opacity=op, name=f'layer{k}',
                                          reset_camera=False, smooth_shading=False)
                self.plotter.add_mesh(mesh, scalars='value', cmap='viridis', clim=self.clim, opacity=0.0,
                                      show_scalar_bar=False, name=f'layer_values{k}', reset_camera=False)
            else:
                a = self.plotter.add_mesh(mesh, scalars='value', cmap='viridis', clim=self.clim,
                                          nan_color='lightgray', show_scalar_bar=False, name=f'layer{k}',
                                          opacity=op, reset_camera=False)
            self._block_actor = self._block_actor or a
            self._block_layers.append(k)
            self.meshes['3d'].append(mesh)
            edges = mesh.extract_surface(algorithm='dataset_surface').extract_feature_edges(
                feature_angle=45, boundary_edges=True, non_manifold_edges=False,
                manifold_edges=False, feature_edges=True)
            if edges.n_points:
                self.plotter.add_mesh(edges, color='#344454', line_width=1, opacity=0.6,
                                      name=f'edges{k}', pickable=False, reset_camera=False)
        if self._block_actor is None:
            raise ValueError('3D block contains no active cells')
        if (s.block_opacity < 1.0 or s.layer_opacity is not None) and peeling_supported():
            self.plotter.enable_depth_peeling(number_of_peels=8, occlusion_ratio=0.0)
            self._wants_peeling = True
        else:
            self.depth_peeling = False       # fallback: VTK default alpha blending (no peeling)

    def _add_particles(self, view):
        import pyvista as pv
        s = self.spec
        block = view == '3d'; ve = s.ve
        lw = max(s.pathline_width * self.scale, 1.0)
        if self.shown:
            pts, lines, cols, start = [], [], [], 0
            for n in self.shown:
                p = self.paths[n]
                xyz = display_xyz(p.points, self.pump, block, ve); m = len(xyz)
                pts.append(xyz); lines.append(np.r_[m, np.arange(start, start + m)]); start += m
                cols.append(np.repeat(vs.hex_rgb(vs.layer_color(vs.seed_layer(p)))[None], m, axis=0))
            ref = pv.PolyData(np.concatenate(pts), lines=np.concatenate(lines).astype(np.int64))   # lines only: no vertex squares
            ref.point_data['rgb'] = np.concatenate(cols)
            self.plotter.add_mesh(ref, scalars='rgb', rgb=True, opacity=s.pathline_opacity, line_width=lw,
                                  name='ref', reset_camera=False, show_scalar_bar=False)
        cloud = pv.PolyData(np.zeros((self.anim.count, 3)))
        cloud.point_data['rgb'] = np.stack([vs.hex_rgb(vs.layer_color(k)) for k in self.anim.particle_layers()]) \
            if self.anim.count else np.zeros((0, 3), np.uint8)
        self.plotter.add_mesh(cloud, scalars='rgb', rgb=True, point_size=max(s.particle_size * self.scale, 2.0),
                              render_points_as_spheres=True, name='particles', reset_camera=False,
                              show_scalar_bar=False)
        trails = pv.PolyData(np.zeros((1, 3)), lines=np.zeros(0, dtype=np.int64))
        trails.point_data['rgba'] = np.zeros((1, 4), np.uint8)
        self.plotter.add_mesh(trails, scalars='rgba', rgba=True, line_width=max(2.0 * self.scale, 1.5),
                              name='trails', reset_camera=False, show_scalar_bar=False)
        self.meshes[f'p_{view}'] = (cloud, trails)

    def _cameras(self):
        for col, view in enumerate(self.views):
            self.plotter.subplot(1, col)
            if view == 'map':
                self.plotter.view_xy(); self.plotter.enable_parallel_projection()
                self.plotter.reset_camera()
                self._fit_map()
            else:
                center = np.asarray(self.plotter.renderer.center if hasattr(self.plotter.renderer, 'center')
                                    else self.plotter.center, float)
                self.orbit = default_orbit(self.spec, center, self.span, self.pump.transform.rotation_deg)
                if self.spec.camera_start is None:
                    from dataclasses import replace as _r
                    focal = _bounds_center(self.plotter.renderer)
                    self.orbit = _r(self.orbit, focal=tuple(map(float, focal)))
                    self.orbit = _r(self.orbit, distance=self.safe_distance())
                self.n_frames = self.spec.n_frames
                self._set_camera(0)

    def _fit_map(self, top_reserved=0.17, margin=0.03):
        """Map fills its row (parallel projection), with the subtitle band at the top kept free."""
        ren = self.plotter.renderer
        b = ren.ComputeVisiblePropBounds()          # map + scale bar + north arrow
        w, h = b[1] - b[0], b[3] - b[2]
        vp = ren.GetViewport()
        aspect = ((vp[2] - vp[0]) * self.spec.width) / ((vp[3] - vp[1]) * self.spec.height)
        usable = 1 - top_reserved - margin
        scale = max(h / 2 / usable, w / 2 / aspect / (1 - 2 * margin))
        cam = ren.GetActiveCamera()
        cx, cy = (b[0] + b[1]) / 2, (b[2] + b[3]) / 2
        cy_view = cy + scale * (top_reserved - margin) / 1.0     # shift the map down below the subtitles
        fz = cam.GetFocalPoint()[2]; pz = cam.GetPosition()[2]
        cam.SetFocalPoint(cx, cy_view, fz); cam.SetPosition(cx, cy_view, pz)
        cam.SetParallelScale(scale)

    def safe_distance(self, margin=0.04, top_reserved=0.12):
        """Smallest fixed camera distance that keeps every visible 3D prop inside the viewport
        for EVERY pose of the orbit (sampled densely), with a margin and the subtitle band kept free."""
        ren = self.plotter.renderer
        b = ren.ComputeVisiblePropBounds()
        corners = np.array([[x, y, z] for x in b[:2] for y in b[2:4] for z in b[4:]], float)
        vp = ren.GetViewport()
        w = (vp[2] - vp[0]) * self.spec.width; h = (vp[3] - vp[1]) * self.spec.height
        tan_v = math.tan(math.radians(ren.GetActiveCamera().GetViewAngle()) / 2.0)
        tan_y = tan_v * (1 - top_reserved - margin)
        tan_x = tan_v * (w / h) * (1 - 2 * margin)
        focal = np.asarray(self.orbit.focal, float)
        need = 0.0
        frames = self.spec.orbit_frames if self.spec.camera else 1
        for u in np.linspace(0.0, 1.0, 73 if self.spec.camera else 1):
            pos, f, up, _ = orbit_pose(self.orbit, u * self.orbit.duration)
            d = (pos - f) / np.linalg.norm(pos - f)
            fwd = -d
            right = np.cross(fwd, up); right /= np.linalg.norm(right)
            upv = np.cross(right, fwd)
            v = corners - focal
            x = np.abs(v @ right); y = v @ upv; z = v @ fwd
            # shift the vertical centre down so the reserved top band stays free
            need = max(need, float(np.max(x / tan_x - z)),
                       float(np.max(np.abs(y) / tan_y - z)))
        return need

    def _set_camera(self, frame):
        col = self.views.index('3d')
        self.plotter.subplot(1, col)
        u = orbit_progress(frame, self.spec.orbit_frames) if self.spec.camera else 0.0
        pos, focal, up, az = orbit_pose(self.orbit, u * self.orbit.duration)
        self.plotter.camera_position = [tuple(pos), tuple(focal), up]
        self.plotter.renderer.ResetCameraClippingRange()
        self.camera_state = dict(position=pos.tolist(), focal_point=focal.tolist(), azimuth=az,
                                 elevation=float(np.degrees(np.arcsin(np.clip((pos - focal)[2] / max(
                                     float(np.linalg.norm(pos - focal)), 1e-12), -1, 1)))),
                                 distance=float(np.linalg.norm(pos - focal)), progress=u)

    # -- per frame -----------------------------------------------------------------------
    def set_step(self, values, valid, totim, unit):
        from pump_viewer.ui.geometry import set_values
        for view in self.views:
            for mesh in self.meshes[view]:
                if view == 'map':
                    set_values(mesh, np.asarray(values[self.spec.layer]).reshape(-1),
                               np.asarray(valid[self.spec.layer]).reshape(-1), map_view=True)
                else:
                    set_values(mesh, values, valid)
        for col, view in enumerate(self.views):
            if view == 'map':
                self.plotter.subplot(1, col)
                from pump_viewer.ui.offscreen_export import _add_contours
                _add_contours(self.plotter, self.pump, values[self.spec.layer], valid[self.spec.layer],
                              0.5 if self.spec.mode == 'drawdown' else 1.0, font_size=int(round(20 * self.scale)),
                              dark=self.spec.mode == 'drawdown',              # RC-05: GUI contour contrast
                              line_width=max(1.25, 1.7 * self.scale))
        self.plotter.subplot(0, 0)
        u = unit[:-1] if (float(totim) == 1.0 and unit.endswith('s')) else unit
        t = self.plotter.add_text(f'TOTIM {totim:g} {u}', position=(0.80, 0.22), viewport=True,
                                  font_size=self._px(40), color=TEXT, name='totim')
        _style_text(t, bold=True)

    def set_time(self, frame):
        t = frame / self.spec.fps
        if '3d' in self.views:
            self._set_camera(frame)
        if self.anim is not None:
            pos, _ = self.anim.positions(t)
            tp, lines, age, lay = self.anim.trail_arrays(t)
            if len(tp):
                cols = np.stack([vs.hex_rgb(vs.layer_color(k)) for k in range(int(lay.max()) + 1)])[lay]
                rgba = vs.trail_rgba(age, cols, self.spec.trail_opacity)
            for view in self.views:
                block = view == '3d'
                cloud, trails = self.meshes[f'p_{view}']
                cloud.points = display_xyz(pos, self.pump, block, self.spec.ve)
                if len(tp):
                    trails.points = display_xyz(tp, self.pump, block, self.spec.ve); trails.lines = lines
                    trails.point_data['rgba'] = rgba
                else:
                    trails.points = np.zeros((1, 3)); trails.lines = np.zeros(0, dtype=np.int64)
                    trails.point_data['rgba'] = np.zeros((1, 4), np.uint8)
            self.particle_state = pos

    def image(self):
        img = self.plotter.screenshot(return_img=True, window_size=(self.spec.width, self.spec.height))
        if self.depth_peeling is None and getattr(self, '_wants_peeling', False):
            col = self.views.index('3d') if '3d' in self.views else 0
            self.plotter.subplot(1, col)
            self.depth_peeling = bool(self.plotter.renderer.GetLastRenderingUsedDepthPeeling())
        return np.asarray(img)[..., :3]

    def close(self):
        self.plotter.close()


def peeling_supported():
    """Depth peeling for the off-screen exporter is OFF unless PUMP_VIEWER_DEPTH_PEELING=1.

    Checked in stage 9.4 on the Linux off-screen backend (VTK 9.7.2): with depth peeling the
    translucent 3D block disappeared completely in the multi-viewport export template (control
    frame p1), while default alpha blending renders it. Fallback = VTK default alpha blending; the
    JSON records `depth_peeling_used`.
    """
    import os
    return os.environ.get('PUMP_VIEWER_DEPTH_PEELING') == '1'


def _bounds_center(renderer):
    b = renderer.ComputeVisiblePropBounds()
    return np.array([(b[0] + b[1]) / 2, (b[2] + b[3]) / 2, (b[4] + b[5]) / 2])


def _darker(color, f=0.62):
    c = vs.hex_rgb(color).astype(float) * f
    return '#%02x%02x%02x' % tuple(int(v) for v in c)
