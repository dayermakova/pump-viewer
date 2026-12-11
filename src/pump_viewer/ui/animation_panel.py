"""Animation dock (V1 stage 7): particle motion + camera orbit controls."""
from __future__ import annotations
from PySide6.QtWidgets import (QWidget, QGroupBox, QGridLayout, QHBoxLayout, QVBoxLayout, QLabel, QComboBox,
                               QCheckBox, QPushButton, QDoubleSpinBox, QSlider)
from PySide6.QtCore import Qt
from pump_viewer.animation import (COUNT_PRESETS, TRAIL_PRESETS, ILLUSTRATIVE, TRAVEL_TIME, ParticleAnimation)
from pump_viewer.animation.camera import ORBIT_ANGLES


class AnimationPanel(QWidget):
    def __init__(self, window, controller):
        super().__init__(window)
        self.window, self.ctl = window, controller
        self.start_view = self.end_view = None
        # -- particles ------------------------------------------------------------
        pg = QGroupBox('Particle animation'); g = QGridLayout(pg)
        self.animate = QCheckBox('Animate particles')
        self.mode = QComboBox()
        self.mode.addItem('Illustrative motion', ILLUSTRATIVE)
        self.mode.addItem('Estimated travel time — frozen flow field', TRAVEL_TIME)
        self.count = QComboBox()
        for n in COUNT_PRESETS:
            self.count.addItem(str(n), n)
        self.count.setCurrentText('100')
        self.speed = QDoubleSpinBox(); self.speed.setRange(0.1, 10.0); self.speed.setSingleStep(0.25)
        self.speed.setValue(1.0); self.speed.setSuffix('×')
        self.trail = QComboBox()
        for name, sec in TRAIL_PRESETS.items():
            self.trail.addItem(name, sec)
        self.loop = QCheckBox('Loop particles'); self.loop.setChecked(True)
        self.frozen = QCheckBox('Use frozen reference pathlines during model playback')
        self.opacity = QSlider(Qt.Horizontal); self.opacity.setRange(5, 100); self.opacity.setValue(30)
        self.opacity_label = QLabel('30%')
        # V1 stage 9.4B: Scientific / Presentation style, seed-layer display, reference lines
        self.style = QComboBox()
        self.style.addItem('Scientific (all lines)', 'scientific')
        self.style.addItem('Presentation (32 lines)', 'presentation')
        self.style.setToolTip('Display style only: all calculated pathlines are kept for analysis')
        self.layers = QComboBox()
        self.layers.addItem('All seed layers', None)
        self.show_lines = QCheckBox('Reference lines'); self.show_lines.setChecked(True)
        self.show_lines.setToolTip('Hide the thin reference lines; particles keep moving')
        self.pause_p = QPushButton('Pause'); self.label = QLabel(''); self.label.setWordWrap(True)
        self.label.setStyleSheet('color:#0e7490;font-weight:600')
        g.addWidget(self.animate, 0, 0); g.addWidget(self.pause_p, 0, 1)
        g.addWidget(QLabel('Motion mode'), 1, 0); g.addWidget(self.mode, 1, 1, 1, 3)
        g.addWidget(QLabel('Particle count'), 2, 0); g.addWidget(self.count, 2, 1)
        g.addWidget(QLabel('Speed multiplier'), 2, 2); g.addWidget(self.speed, 2, 3)
        g.addWidget(QLabel('Trail length'), 3, 0); g.addWidget(self.trail, 3, 1)
        g.addWidget(self.loop, 3, 2, 1, 2)
        g.addWidget(QLabel('Block opacity'), 4, 0); g.addWidget(self.opacity, 4, 1, 1, 2); g.addWidget(self.opacity_label, 4, 3)
        g.addWidget(self.frozen, 5, 0, 1, 4)
        g.addWidget(QLabel('Style'), 6, 0); g.addWidget(self.style, 6, 1)
        g.addWidget(QLabel('Seeds'), 6, 2); g.addWidget(self.layers, 6, 3)
        g.addWidget(self.show_lines, 7, 0, 1, 2)
        g.addWidget(self.label, 8, 0, 1, 4)
        # -- camera ---------------------------------------------------------------
        cg = QGroupBox('Camera orbit'); c = QGridLayout(cg)
        self.angle = QComboBox()
        for a in ORBIT_ANGLES:
            self.angle.addItem(f'{a}°', float(a))
        self.angle.setCurrentText('60°')
        self.duration = QDoubleSpinBox(); self.duration.setRange(2, 120); self.duration.setValue(12); self.duration.setSuffix(' s')
        self.elevation = QDoubleSpinBox(); self.elevation.setRange(5, 85); self.elevation.setValue(35); self.elevation.setSuffix('°')
        self.direction = QComboBox(); self.direction.addItems(['Clockwise', 'Counter-clockwise'])
        self.orbit_loop = QCheckBox('Loop')
        self.centre = QComboBox(); self.centre.addItem('Model centre', 'model'); self.centre.addItem('Current focal point', 'focal')
        self.play = QPushButton('Play'); self.pause = QPushButton('Pause'); self.stop = QPushButton('Stop')
        self.reset = QPushButton('Reset camera')
        self.set_start = QPushButton('Set current view as start'); self.set_end = QPushButton('Set current view as end')
        self.views = QLabel('Start: current view · End: start + angle'); self.views.setWordWrap(True)
        c.addWidget(QLabel('Angle'), 0, 0); c.addWidget(self.angle, 0, 1)
        c.addWidget(QLabel('Duration'), 0, 2); c.addWidget(self.duration, 0, 3)
        c.addWidget(QLabel('Elevation'), 1, 0); c.addWidget(self.elevation, 1, 1)
        c.addWidget(self.direction, 1, 2); c.addWidget(self.orbit_loop, 1, 3)
        c.addWidget(QLabel('Orbit centre'), 5, 0); c.addWidget(self.centre, 5, 1, 1, 3)
        row = QHBoxLayout()
        for b in (self.play, self.pause, self.stop, self.reset):
            row.addWidget(b)
        c.addLayout(row, 2, 0, 1, 4)
        c.addWidget(self.set_start, 3, 0, 1, 2); c.addWidget(self.set_end, 3, 2, 1, 2)
        c.addWidget(self.views, 4, 0, 1, 4)
        self.play_all = QPushButton('Play all (model time + particles + camera)')
        self.status = QLabel(''); self.status.setWordWrap(True)
        self.export = QPushButton('Export animation...')
        self.export_dialog = None
        top = QHBoxLayout(self); top.addWidget(pg, 3); right = QVBoxLayout()
        right.addWidget(cg); right.addWidget(self.play_all); right.addWidget(self.export); right.addWidget(self.status); right.addStretch(1)
        top.addLayout(right, 2)
        # -- wiring -----------------------------------------------------------------
        self.animate.toggled.connect(self._toggle_particles)
        self.pause_p.clicked.connect(self._pause_particles)
        for w in (self.mode, self.count, self.trail, self.style, self.layers):
            w.currentIndexChanged.connect(self._restart_particles)
        self.show_lines.toggled.connect(lambda on: (self.ctl.set_show_lines(on), self.sync()))
        self.speed.valueChanged.connect(self._restart_particles)
        self.loop.toggled.connect(self._restart_particles)
        self.frozen.toggled.connect(self._restart_particles)
        self.opacity.valueChanged.connect(self._opacity)
        self.play.clicked.connect(self._play_orbit)
        self.pause.clicked.connect(self._pause_orbit)
        self.stop.clicked.connect(self.ctl.stop_orbit)
        self.reset.clicked.connect(self.ctl.reset_camera)
        self.set_start.clicked.connect(lambda: self._set_view('start'))
        self.set_end.clicked.connect(lambda: self._set_view('end'))
        self.play_all.clicked.connect(self.play_everything)
        self.export.clicked.connect(self.open_export)
        self.ctl.changed.connect(self.sync)
        self.sync()

    # -- particles ---------------------------------------------------------------
    def particle_options(self):
        from pump_viewer.animation import style as vs
        st = vs.STYLES[self.style.currentData()]
        trail = self.trail.currentData() if st.name == 'scientific' else st.trail_seconds
        return dict(count=self.count.currentData(), mode=self.mode.currentData(), speed=self.speed.value(),
                    loop=self.loop.isChecked(), trail_seconds=trail,
                    frozen=self.frozen.isChecked(), block_opacity=self.opacity.value() / 100,
                    style=st.name, layers=self.layers.currentData(), show_lines=self.show_lines.isChecked())

    def refresh_layers(self):
        """Seed-layer choices from the calculated pathlines: each layer alone and all together."""
        from pump_viewer.animation import style as vs
        panel = getattr(self.window, 'particle_panel', None)
        results = list(getattr(panel, 'results', ()) or ())
        layers = sorted({vs.seed_layer(p) for p in results[0].paths}) if results else []
        want = [None] + [(k,) for k in layers] if len(layers) > 1 else [None]
        have = [self.layers.itemData(n) for n in range(self.layers.count())]
        if have != want:
            self.layers.blockSignals(True); self.layers.clear()
            self.layers.addItem(' + '.join(f'L{k + 1}' for k in layers) or 'All seed layers', None)
            for k in layers if len(layers) > 1 else []:
                self.layers.addItem(f'L{k + 1} only', (k,))
            self.layers.blockSignals(False)

    def _toggle_particles(self, on):
        if on:
            try:
                self.ctl.start_particles(**self.particle_options())
                self.status.setText('')
            except ValueError as exc:
                self.status.setText(str(exc))
                self.animate.blockSignals(True); self.animate.setChecked(False); self.animate.blockSignals(False)
        elif self.ctl.anim is not None:
            self.ctl.stop_particles()

    def _restart_particles(self, *_):
        if self.animate.isChecked():
            self.ctl.stop_particles(); self._toggle_particles(True)
            self.animate.blockSignals(True); self.animate.setChecked(self.ctl.anim is not None)
            self.animate.blockSignals(False)
        self.sync()

    def _pause_particles(self):
        if self.ctl.particles_running:
            self.ctl.pause_particles()
        else:
            self.ctl.resume_particles()

    def _opacity(self, v):
        self.opacity_label.setText(f'{v}%'); self.ctl.set_block_opacity(v / 100)

    # -- camera ------------------------------------------------------------------------
    def _set_view(self, which):
        pos = tuple(self.window.block_plot.camera.position)
        if which == 'start':
            self.start_view = pos
        else:
            self.end_view = pos
        self._describe_views()

    def _describe_views(self):
        try:
            spec = self.orbit_spec()
        except Exception:
            return
        end = spec.start_azimuth + spec.sweep
        self.views.setText(f'Start azimuth {spec.start_azimuth % 360:.1f}° → end {end % 360:.1f}° '
                           f'(sweep {spec.sweep:+.1f}°), elevation {spec.elevation:.0f}°, distance {spec.distance:,.0f}')

    def orbit_spec(self):
        return self.ctl.make_orbit(angle=self.angle.currentData(), duration=self.duration.value(),
                                   elevation=self.elevation.value(),
                                   clockwise=self.direction.currentIndex() == 0, loop=self.orbit_loop.isChecked(),
                                   start=self.start_view, end=self.end_view, centre=self.centre.currentData())

    def _play_orbit(self):
        if self.ctl.orbit is not None and not self.ctl.orbit_running:
            self.ctl.resume_orbit(); return
        self.ctl.play_orbit(self.orbit_spec()); self._describe_views()

    def _pause_orbit(self):
        self.ctl.pause_orbit()

    def play_everything(self):
        """Model playback + illustrative particles on frozen reference pathlines + camera orbit."""
        if not self.frozen.isChecked():
            self.frozen.setChecked(True)
        if self.mode.currentData() == TRAVEL_TIME:
            self.mode.setCurrentIndex(0)
        if not self.animate.isChecked():
            self.animate.setChecked(True)
        if self.ctl.anim is None:
            return
        self._play_orbit()
        self.window.playback.play()

    def open_export(self):
        """Stage 8: deterministic off-screen export in a separate worker process."""
        if self.window.pump is None or getattr(self.window, "_vtk_export_dialog", None) is not None:
            return None
        from .animation_export_dialog import AnimationExportDialog
        if self.export_dialog is None:
            self.export_dialog = AnimationExportDialog(self.window, self)
        dlg = self.export_dialog
        dlg.particle_mode.setCurrentIndex(self.mode.currentIndex())
        dlg.ch_particles.setChecked(self.animate.isChecked())
        dlg.update_info()
        dlg.show(); dlg.raise_()
        return dlg

    def shutdown_export(self):
        if self.export_dialog is not None:
            self.export_dialog.worker.shutdown()

    def sync(self):
        ctl = self.ctl
        self.refresh_layers()
        playing = bool(getattr(self.window.playback, 'active', False))
        tt_ok = True
        panel = getattr(self.window, 'particle_panel', None)
        results = list(getattr(panel, 'results', ()) or ())
        if results:
            tt_ok = all(p.point_times is not None for p in results[0].paths if len(p.points) > 1)
        item = self.mode.model().item(1)
        item.setEnabled(tt_ok and not playing)
        self.mode.setItemData(1, ('Disabled: ' + ('model time is playing' if playing else
                                  'no per-segment travel times (porosity not available)')) if not (tt_ok and not playing)
                              else 'Positions from cumulative estimated travel time (frozen flow field)', Qt.ToolTipRole)
        key = ''
        if ctl.anim is not None:
            from pump_viewer.animation import style as vs
            key = '<br>' + ' &nbsp; '.join(f"<span style='color:{vs.layer_color(k)}'>●</span> L{k + 1} seeds"
                                           for k in sorted({int(k) for k in ctl.anim.track_layer}))
        self.label.setTextFormat(Qt.RichText)
        self.label.setText((ctl.label() or 'Illustrative particle motion (not a transient transport simulation)') + key)
        self.pause_p.setText('Resume' if ctl.anim is not None and not ctl.particles_running else 'Pause')
        if ctl.anim is None and self.animate.isChecked():
            self.animate.blockSignals(True); self.animate.setChecked(False); self.animate.blockSignals(False)
        if ctl.message:
            self.status.setText(ctl.message); self.window.statusBar().showMessage(ctl.message, 8000); ctl.message = ''
