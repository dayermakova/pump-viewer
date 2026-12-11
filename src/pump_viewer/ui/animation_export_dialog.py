"""Export animation dialog (V1 stage 8).

Builds a frozen ExportSpec from the current window state (mode, layer, VE,
cutaway, block opacity, 3D camera, particle settings) plus the export options,
then hands it to AnimationExportWorker (separate process). UI text: English.
"""
from __future__ import annotations
import os
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QDialog, QGridLayout, QVBoxLayout, QHBoxLayout, QLabel, QComboBox, QCheckBox,
                               QPushButton, QDoubleSpinBox, QLineEdit, QFileDialog, QProgressBar, QGroupBox)

from pump_viewer.animation.export_spec import (ExportSpec, ExportError, RESOLUTIONS, FRAME_RATES)
from pump_viewer.animation.particles import ILLUSTRATIVE, TRAVEL_TIME
from pump_viewer.animation import encoders
from .animation_export_worker import AnimationExportWorker

SUFFIX = {'mp4': '.mp4', 'gif': '.gif', 'png': ''}


def _fmt_s(sec):
    sec = max(0, int(round(sec or 0)))
    return f'{sec // 60}:{sec % 60:02d}'


class AnimationExportDialog(QDialog):
    def __init__(self, window, panel=None, *, probe=True):
        super().__init__(window)
        self.setWindowTitle('Export animation')
        self.window, self.panel = window, panel
        self.worker = AnimationExportWorker(self)
        self.worker.progress.connect(self._progress)
        self.worker.finished.connect(self._finished)
        pump = window.pump
        self.totims = [float(p.totim) for p in pump.heads.time_axis.points]
        self.frozen_spec = None
        # -- widgets --------------------------------------------------------------------
        self.view = QComboBox()
        for label, v in (('Map', 'map'), ('3D block', '3d'), ('Combined (map + 3D)', 'combined')):
            self.view.addItem(label, v)
        self.view.setCurrentIndex(2)
        self.fmt = QComboBox()
        for label, v in (('MP4 (H.264)', 'mp4'), ('GIF', 'gif'), ('PNG sequence', 'png')):
            self.fmt.addItem(label, v)
        self.resolution = QComboBox()
        for k, (w, h) in RESOLUTIONS.items():
            self.resolution.addItem(f'{k} ({w}×{h})', k)
        self.resolution.setCurrentIndex(1)
        self.fps = QComboBox()
        for f in FRAME_RATES:
            self.fps.addItem(f'{f} FPS', f)
        self.fps.setCurrentIndex(1)
        self.duration = QDoubleSpinBox(); self.duration.setRange(0.1, 600); self.duration.setDecimals(2)
        self.duration.setValue(10); self.duration.setSuffix(' s')
        self.start = QComboBox(); self.end = QComboBox(); self.reference = QComboBox()
        for i, t in enumerate(self.totims):
            for box in (self.start, self.end, self.reference):
                box.addItem(f'{t:g}', i)
        self.end.setCurrentIndex(len(self.totims) - 1)
        current = int(getattr(window.state, 'requested_time_index', 0))
        self.reference.setCurrentIndex(current)
        self.ch_model = QCheckBox('Model time (saved TOTIM steps)')
        self.ch_camera = QCheckBox('Camera orbit')
        self.ch_particles = QCheckBox('Particles')
        self.ch_model.setChecked(len(self.totims) > 1)
        self.ch_camera.setChecked(True)
        self.particle_mode = QComboBox()
        self.particle_mode.addItem('Illustrative motion', ILLUSTRATIVE)
        self.particle_mode.addItem('Estimated travel time — frozen flow field', TRAVEL_TIME)
        self.preset = QCheckBox('Presentation preset (pathlines 15 %, 100 particles, block opacity 30 %, white)')
        self.preset.setChecked(True)
        self.output = QLineEdit(str(Path.home() / f'{window.pump.metadata.name}_animation.mp4'))
        self.browse = QPushButton('Browse...')
        self.ffmpeg = QLineEdit(); self.ffmpeg.setPlaceholderText('optional: path to ffmpeg (else bundled → PATH)')
        self.info = QLabel(''); self.info.setWordWrap(True)
        self.encoder = QLabel(''); self.encoder.setWordWrap(True)
        self.bar = QProgressBar(); self.bar.setRange(0, 1); self.bar.setValue(0)
        self.status = QLabel(''); self.status.setWordWrap(True)
        self.export_btn = QPushButton('Export'); self.cancel_btn = QPushButton('Cancel'); self.close_btn = QPushButton('Close')
        self.cancel_btn.setEnabled(False)
        if getattr(window, '_guided_pmwin', False):
            self.view.setCurrentIndex(0)
            self.resolution.setCurrentIndex(0)
            self.fps.setCurrentIndex(0)
            self.duration.setValue(12)
            self.ch_camera.setChecked(False)
            self.preset.setChecked(False)
        # -- layout ------------------------------------------------------------------------
        g = QGridLayout()
        rows = [('View', self.view), ('Format', self.fmt), ('Resolution', self.resolution), ('Frame rate', self.fps),
                ('Duration', self.duration), ('Start TOTIM', self.start), ('End TOTIM', self.end)]
        for r, (label, w) in enumerate(rows):
            g.addWidget(QLabel(label), r, 0); g.addWidget(w, r, 1)
        ch = QGroupBox('Animated channels'); c = QGridLayout(ch)
        c.addWidget(self.ch_model, 0, 0, 1, 2); c.addWidget(self.ch_camera, 1, 0, 1, 2)
        c.addWidget(self.ch_particles, 2, 0); c.addWidget(self.particle_mode, 2, 1)
        c.addWidget(QLabel('Frozen reference TOTIM'), 3, 0); c.addWidget(self.reference, 3, 1)
        out = QHBoxLayout(); out.addWidget(self.output, 1); out.addWidget(self.browse)
        buttons = QHBoxLayout(); buttons.addStretch(1)
        for b in (self.export_btn, self.cancel_btn, self.close_btn):
            buttons.addWidget(b)
        lay = QVBoxLayout(self)
        lay.addLayout(g); lay.addWidget(ch); lay.addWidget(self.preset)
        lay.addWidget(QLabel('Output')); lay.addLayout(out)
        lay.addWidget(QLabel('FFmpeg (optional for MP4)'))
        encoder_row=QHBoxLayout(); encoder_row.addWidget(self.ffmpeg,1)
        choose_encoder=QPushButton('Choose…'); encoder_row.addWidget(choose_encoder)
        def browse_encoder():
            path,_=QFileDialog.getOpenFileName(self,'Choose installed FFmpeg executable','/opt/homebrew/bin' if os.path.isdir('/opt/homebrew/bin') else str(Path.home()))
            if path: self.ffmpeg.setText(path); self.probe_encoder()
        choose_encoder.clicked.connect(browse_encoder); lay.addLayout(encoder_row)
        lay.addWidget(self.encoder); lay.addWidget(self.info)
        lay.addWidget(self.bar); lay.addWidget(self.status); lay.addLayout(buttons)
        # -- wiring ------------------------------------------------------------------------
        for w in (self.view, self.fmt, self.resolution, self.fps, self.start, self.end, self.reference,
                  self.particle_mode):
            w.currentIndexChanged.connect(self.update_info)
        self.fmt.currentIndexChanged.connect(self._fix_suffix)
        self.duration.valueChanged.connect(self.update_info)
        for w in (self.ch_model, self.ch_camera, self.ch_particles, self.preset):
            w.toggled.connect(self.update_info)
        self.ffmpeg.editingFinished.connect(self.probe_encoder)
        self.browse.clicked.connect(self._browse)
        self.export_btn.clicked.connect(self.start_export)
        self.cancel_btn.clicked.connect(self.worker.cancel)
        self.close_btn.clicked.connect(self.close)
        self.mp4_ok = None
        self.update_info()
        if probe:
            self.probe_encoder()

    # -- encoder ---------------------------------------------------------------------------
    def probe_encoder(self):
        ok, path, source, msg = encoders.mp4_available(self.ffmpeg.text().strip() or None)
        self.set_mp4_available(ok, f'FFmpeg: {path} ({source}), H.264 probe passed' if ok else
                               (f'MP4 disabled: {msg}' if path else 'FFmpeg not found — MP4 disabled')
                               + '; use GIF or PNG sequence (nothing is downloaded automatically)')
        self.update_info()

    def set_mp4_available(self, ok, text=''):
        self.mp4_ok = bool(ok)
        item = self.fmt.model().item(0)
        item.setEnabled(self.mp4_ok)
        if not self.mp4_ok and self.fmt.currentData() == 'mp4':
            self.fmt.setCurrentIndex(2)
        self.encoder.setText(text or ('MP4 available' if self.mp4_ok else 'MP4 unavailable — choose GIF or PNG sequence'))

    def _fix_suffix(self):
        p = Path(self.output.text())
        stem = p.with_suffix('') if p.suffix.lower() in ('.mp4', '.gif') else p
        self.output.setText(str(stem) + SUFFIX[self.fmt.currentData()])

    def _browse(self):
        if self.fmt.currentData() == 'png':
            d = QFileDialog.getExistingDirectory(self, 'Parent folder for the PNG sequence')
            if d:
                self.output.setText(str(Path(d) / 'png_sequence'))
            return
        f, _ = QFileDialog.getSaveFileName(self, 'Export animation', self.output.text())
        if f:
            self.output.setText(f); self._fix_suffix()

    # -- spec ---------------------------------------------------------------------------------
    def build_spec(self):
        """Freeze the current window + dialog state into an ExportSpec."""
        w, st = self.window, self.window.state
        width, height = RESOLUTIONS[self.resolution.currentData()]
        camera_start = None
        plot = getattr(w, 'block_plot', None)
        if self.view.currentData() != 'map' and plot is not None:
            cam = plot.camera
            camera_start = (tuple(map(float, cam.position)), tuple(map(float, cam.focal_point)),
                            tuple(map(float, cam.up)))
        panel = self.panel
        kw = {}
        if panel is not None:
            kw.update(orbit_angle=float(panel.angle.currentData()), orbit_elevation=float(panel.elevation.value()),
                      orbit_clockwise=panel.direction.currentIndex() == 0,
                      block_opacity=panel.opacity.value() / 100,
                      particle_count=int(panel.count.currentData()), particle_speed=float(panel.speed.value()),
                      trail_seconds=float(panel.trail.currentData()))
        spec = ExportSpec(
            output=self.output.text().strip(), view=self.view.currentData(), fmt=self.fmt.currentData(),
            width=width, height=height, fps=int(self.fps.currentData()), duration=float(self.duration.value()),
            mode=st.data_mode, layer=int(st.primary_layer), all_layers=bool(getattr(st, 'all_layers', True)),
            ve=float(st.ve), cutaway=bool(st.cutaway_enabled),
            model_time=self.ch_model.isChecked(), start_index=int(self.start.currentData()),
            end_index=int(self.end.currentData()), fixed_index=int(st.requested_time_index),
            camera=self.ch_camera.isChecked(), camera_start=camera_start,
            particles=self.ch_particles.isChecked(), particle_mode=self.particle_mode.currentData(),
            reference_index=int(self.reference.currentData()) if self.ch_particles.isChecked() else None,
            particle_layers=(int(st.primary_layer),),
            ffmpeg_path=self.ffmpeg.text().strip() or None, **kw)
        if self.preset.isChecked():
            spec = spec.with_preset('presentation')
        return spec

    def update_info(self, *_):
        spec = self.build_spec()
        travel = self.particle_mode.currentData() == TRAVEL_TIME
        lines = [f'{spec.n_frames} frames ({spec.duration:g} s × {spec.fps} FPS)']
        if spec.model_time:
            lines.append(f'{spec.n_steps} saved steps · minimum duration {spec.min_duration:.2f} s at {spec.fps} FPS')
        if spec.particles:
            lines.append(f'Particles on the frozen flow field at TOTIM {self.totims[spec.reference_index]:g}'
                         + (' (estimated travel time)' if travel else ' (illustrative motion)'))
        error = ''
        try:
            spec.validate(len(self.totims))
        except ExportError as exc:
            error = str(exc)
        if spec.fmt == 'mp4' and self.mp4_ok is False:
            error = error or 'MP4 is unavailable (FFmpeg/H.264 not found); choose GIF or PNG sequence'
        self.info.setText('\n'.join(lines) + (f'\n⚠ {error}' if error else ''))
        self.info.setStyleSheet('color:#b91c1c' if error else '')
        self.export_btn.setEnabled(not error and not self.worker.running)
        return error

    # -- run ----------------------------------------------------------------------------------
    def source(self):
        src = getattr(self.window, 'source_args', None)
        if not src:
            raise ValueError('Open the calculated project using File before exporting animation.')
        return src

    def start_export(self):
        if getattr(self.window, "_vtk_export_dialog", None) is not None:
            return
        if self.update_info():
            return
        try:
            spec = self.build_spec()
            if os.path.exists(spec.output):
                self.status.setText(f'Will replace {spec.output} when the export completes')
            self.frozen_spec = spec
            self.worker.start(spec, self.source())
        except (ValueError, RuntimeError, OSError) as exc:
            self.status.setText(f'Error: {exc}'); return
        self.bar.setRange(0, spec.n_frames); self.bar.setValue(0)
        self.export_btn.setEnabled(False); self.cancel_btn.setEnabled(True)
        self.status.setText('Preparing (colour scale, pathlines)…')

    def _progress(self, p):
        if 'frame' not in p:
            return
        self.bar.setValue(int(p['frame']))
        self.status.setText(f"Frame {p['frame']}/{p['n']} · TOTIM {p.get('totim', 0):g} · "
                            f"elapsed {_fmt_s(p.get('elapsed'))} · ETA {_fmt_s(p.get('eta'))}")

    def _finished(self, result, msg):
        self.cancel_btn.setEnabled(False)
        text = {'completed': f'Done: {self.frozen_spec.output if self.frozen_spec else ""}',
                'cancelled': 'Cancelled — partial files removed, nothing written under the final name'}.get(
            result, f'Export failed: {msg}')
        self.status.setText(text)
        self.update_info()

    def closeEvent(self, event):
        self.worker.shutdown()
        super().closeEvent(event)
