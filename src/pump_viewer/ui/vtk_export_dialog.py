"""Modal, responsive configuration and progress for scientific VTK export."""
from __future__ import annotations

from pathlib import Path
import shutil

from PySide6.QtCore import Qt, QUrl, Slot, QTimer
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QComboBox, QDialog,
    QFileDialog, QFormLayout, QHBoxLayout, QLabel, QLineEdit, QListWidget,
    QProgressBar, QPushButton, QSpinBox, QVBoxLayout, QWidget)

from pump_viewer.export.vtk_spec import (VTKExportSpec, VTKTimeSelection,
    estimate_export_size, estimate_peak_ram, require_structured_heads, resolve_export_times, validate_export_spec, validate_hdry)
from .model import reference_label
from .vtk_export_worker import VTKExportWorker


class VTKExportDialog(QDialog):
    def __init__(self, parent, dataset, baseline, mapping, current_index):
        super().__init__(parent)
        require_structured_heads(dataset)
        self.dataset, self.baseline, self.mapping = dataset, baseline, mapping
        self.current_index = current_index
        self._worker = None
        self._close_requested = False
        self._result = None
        self.setWindowTitle('Export time series to VTK')
        self.setMinimumWidth(530)
        self.setWindowModality(Qt.WindowModality.ApplicationModal)
        layout = QVBoxLayout(self)
        intro = QLabel('Scientific cell data · VTU files + PVD time collection\n'
                       'Actual model coordinates and saved simulation times; no vertical exaggeration. Output is NOT anonymized.')
        intro.setWordWrap(True)
        layout.addWidget(intro)
        self.settings = QWidget(self)
        form = QFormLayout(self.settings)
        form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        layout.addWidget(self.settings)

        self.destination = QLineEdit()
        self.destination.setPlaceholderText('Choose a new output directory')
        self.destination.setText(str(Path.home() / 'pump-viewer-vtk'))
        browse = QPushButton('Browse…')
        browse.clicked.connect(self._browse)
        row = QWidget(); row_layout = QHBoxLayout(row); row_layout.setContentsMargins(0,0,0,0)
        row_layout.addWidget(self.destination, 1); row_layout.addWidget(browse)
        form.addRow('Output directory', row)
        self.head = QCheckBox('Hydraulic head'); self.head.setChecked(True)
        self.drawdown = QCheckBox('Drawdown'); self.drawdown.setChecked(baseline is not None and mapping is not None)
        self.drawdown.setEnabled(baseline is not None and mapping is not None)
        form.addRow('Fields', self.head); form.addRow('', self.drawdown)
        reference = QLabel(reference_label(baseline) if baseline is not None else
                           'No reference selected. Choose Analysis → Drawdown reference… to enable drawdown.')
        reference.setWordWrap(True); reference.setTextFormat(Qt.TextFormat.PlainText)
        form.addRow('Reference', reference)
        self.hdry = QLineEdit()
        self.hdry.setObjectName('vtk_hdry')
        self.hdry.setPlaceholderText('Use model marker' if dataset.metadata.hdry is not None else 'Unknown — exclude extreme heads')
        self.hdry.setToolTip('Optional, independently confirmed finite solver marker. Applies to this export and its reference only; blank uses model metadata.')
        form.addRow('HDRY override (optional)', self.hdry)
        self.range_mode = QComboBox()
        self.range_mode.addItem('All saved states', 'all')
        self.range_mode.addItem('Current displayed state', 'current')
        self.range_mode.addItem('Saved state range', 'range')
        if current_index is None:
            self.range_mode.model().item(1).setEnabled(False)
        form.addRow('Time selection', self.range_mode)
        self.start = QComboBox(); self.end = QComboBox()
        axis = dataset.heads.time_axis
        for i, p in enumerate(axis.points):
            label = f'{i+1}: TOTIM {p.totim!r} {axis.unit.value}'
            self.start.addItem(label, float(p.totim)); self.end.addItem(label, float(p.totim))
        self.end.setCurrentIndex(len(axis)-1)
        form.addRow('First saved state', self.start); form.addRow('Last saved state', self.end)
        self.stride = QSpinBox(); self.stride.setRange(1, len(axis)); self.stride.setValue(1)
        form.addRow('Every Nth saved state', self.stride)
        self.layers = QListWidget(); self.layers.setSelectionMode(QAbstractItemView.SelectionMode.MultiSelection)
        for k in range(dataset.grid.nlay):
            self.layers.addItem(f'Layer {k+1}')
            self.layers.item(k).setSelected(True)
        self.layers.setMaximumHeight(100)
        form.addRow('Layers (select one or more)', self.layers)
        self.encoding = QComboBox(); self.encoding.addItem('Appended binary', 'binary'); self.encoding.addItem('ASCII (debug)', 'ascii')
        self.compression = QComboBox(); self.compression.addItem('ZLIB (recommended)', 'zlib'); self.compression.addItem('None', 'none')
        form.addRow('Encoding', self.encoding); form.addRow('Compression', self.compression)
        self.estimate = QLabel(); self.estimate.setWordWrap(True); self.estimate.setTextFormat(Qt.TextFormat.PlainText)
        layout.addWidget(self.estimate)
        self.bar = QProgressBar(); self.bar.setRange(0, 1); self.bar.setValue(0); layout.addWidget(self.bar)
        self.status = QLabel('Ready. Existing output directories will never be overwritten.')
        self.status.setWordWrap(True); self.status.setTextFormat(Qt.TextFormat.PlainText); layout.addWidget(self.status)
        buttons = QHBoxLayout(); layout.addLayout(buttons)
        self.folder_button = QPushButton('Open output folder'); self.folder_button.setEnabled(False)
        self.folder_button.clicked.connect(self._open_folder); buttons.addWidget(self.folder_button)
        buttons.addStretch(1)
        self.export_button = QPushButton('Export'); self.export_button.clicked.connect(self._start); buttons.addWidget(self.export_button)
        self.cancel_button = QPushButton('Cancel export'); self.cancel_button.setEnabled(False)
        self.cancel_button.clicked.connect(self.cancel); buttons.addWidget(self.cancel_button)
        self.close_button = QPushButton('Close'); self.close_button.clicked.connect(self.reject); buttons.addWidget(self.close_button)
        for widget in (self.range_mode, self.start, self.end, self.encoding, self.compression):
            widget.currentIndexChanged.connect(self._update_options)
        self.hdry.textChanged.connect(self._update_options)
        self.stride.valueChanged.connect(self._update_options)
        self.layers.itemSelectionChanged.connect(self._update_options)
        self.head.toggled.connect(self._update_options); self.drawdown.toggled.connect(self._update_options)
        self._path_timer = QTimer(self); self._path_timer.setSingleShot(True)
        self._path_timer.setInterval(250); self._path_timer.timeout.connect(self._update_options)
        self.destination.textChanged.connect(lambda *_: self._path_timer.start())
        self._update_options()

    def _browse(self):
        directory = QFileDialog.getExistingDirectory(self, 'Choose parent directory for a new VTK dataset',
                                                      str(Path(self.destination.text()).expanduser().parent))
        if directory:
            self.destination.setText(str(Path(directory) / 'pump-viewer-vtk'))

    def _spec(self):
        if not self.destination.text().strip():
            raise ValueError('Choose an output directory.')
        mode = self.range_mode.currentData()
        if mode == 'current':
            if self.current_index is None:
                raise ValueError('No displayed saved state is ready yet.')
            times = VTKTimeSelection(single_index=self.current_index)
        elif mode == 'range':
            times = VTKTimeSelection(self.start.currentData(), self.end.currentData(), self.stride.value())
        else:
            times = VTKTimeSelection(stride=self.stride.value())
        fields = tuple(name for name, box in (('head',self.head),('drawdown',self.drawdown)) if box.isChecked())
        layers = tuple(i+1 for i in range(self.layers.count()) if self.layers.item(i).isSelected())
        encoding = self.encoding.currentData()
        compression = self.compression.currentData() if encoding == 'binary' else 'none'
        marker = self.hdry.text().strip()
        try:
            hdry = validate_hdry(float(marker)) if marker else None
        except ValueError:
            raise ValueError('HDRY must be a finite number or empty.') from None
        return VTKExportSpec(Path(self.destination.text()), fields, times, layers, encoding, compression, hdry)

    @Slot()
    def _update_options(self, *_):
        mode = self.range_mode.currentData()
        self.start.setEnabled(mode == 'range'); self.end.setEnabled(mode == 'range')
        self.stride.setEnabled(mode != 'current'); self.compression.setEnabled(self.encoding.currentData() == 'binary')
        if self._worker is not None:
            return
        try:
            spec = validate_export_spec(self.dataset, self._spec(), baseline=self.baseline, mapping=self.mapping)
            n = len(resolve_export_times(self.dataset.heads.time_axis, spec.times))
            cells = len(spec.layers) * self.dataset.grid.nrow * self.dataset.grid.ncol
            size = estimate_export_size(self.dataset, spec) / 1024**3
            free = shutil.disk_usage(spec.destination.parent).free / 1024**3
            self.estimate.setText(f'{cells:,} cells × {n:,} saved states. Conservative raw-binary estimate: {size:.2f} GiB; '
                f'available: {free:.2f} GiB. Extra peak RAM estimate: {estimate_peak_ram(self.dataset, spec)/1024**3:.2f} GiB (not a bound). '
                + ('HDRY unknown; |h| >= 1e20 is masked as missing, not dry. Confirm solver marker before scientific use. ' if spec.hdry is None and self.dataset.metadata.hdry is None else '') +
                f'Compression and shared vertices may reduce size; ASCII may be larger.' +
                (' Check disk space before exporting.' if size > free else ''))
            self.export_button.setEnabled(True)
        except (ValueError, OSError) as exc:
            self.estimate.setText(str(exc)); self.export_button.setEnabled(False)

    @Slot()
    def _start(self):
        if self._worker is not None:
            return
        try:
            spec = validate_export_spec(self.dataset, self._spec(), baseline=self.baseline, mapping=self.mapping)
            count = len(resolve_export_times(self.dataset.heads.time_axis, spec.times))
        except (ValueError, OSError) as exc:
            self.status.setText(f'Cannot export: {exc}'); self._update_options(); return
        self._result = None
        self.folder_button.setEnabled(False)
        self.settings.setEnabled(False); self.export_button.setEnabled(False); self.close_button.setEnabled(False)
        self.cancel_button.setEnabled(True); self.bar.setRange(0, count); self.bar.setValue(0)
        self.status.setText('Preparing numerical export…')
        worker = VTKExportWorker(self.dataset, spec, baseline=self.baseline, mapping=self.mapping, parent=self)
        self._worker = worker
        worker.progress.connect(self._progress, Qt.ConnectionType.QueuedConnection)
        worker.finished.connect(self._finished, Qt.ConnectionType.QueuedConnection)
        worker.start()

    @Slot(object)
    def _progress(self, p):
        if self._worker is None:
            return
        self.bar.setRange(0, p.total); self.bar.setValue(p.completed)
        if self._worker.cancel_event.is_set():
            return
        totim = '—' if p.totim is None else f'{p.totim:g}'
        self.status.setText(f'{p.stage}\n{p.completed}/{p.total} · TOTIM {totim} · '
                            f'{p.elapsed:.1f} s · {p.bytes_written / 1024**2:.1f} MiB')

    @Slot()
    def cancel(self):
        if self._worker is not None:
            self._worker.cancel(); self.cancel_button.setEnabled(False)
            self.status.setText('Cancelling at the next safe checkpoint (the current VTU write may finish first)…')

    @Slot()
    def _finished(self):
        worker = self._worker
        if worker is None:
            return
        worker.wait()
        self._worker = None
        self._result = worker.result
        if worker.result is not None:
            r = worker.result
            self.bar.setValue(self.bar.maximum())
            self.status.setText(f'Export complete: {r.frame_count} saved states, {r.cell_count:,} cells.\nOpen {r.pvd} in ParaView.')
            self.folder_button.setEnabled(True)
        elif worker.cancelled:
            self.status.setText('Cancelled. No completed output directory was published.')
        else:
            self.status.setText(f'Export failed: {worker.error}')
        worker.deleteLater()
        self.settings.setEnabled(True); self.cancel_button.setEnabled(False); self.close_button.setEnabled(True)
        self._update_options()
        if self._close_requested:
            super().reject()

    def _open_folder(self):
        if self._result is not None:
            if not QDesktopServices.openUrl(QUrl.fromLocalFile(str(self._result.directory))):
                self.status.setText(f'Output directory: {self._result.directory}')

    def reject(self):
        if self._worker is not None:
            self._close_requested = True
            self.cancel()
        else:
            super().reject()

    def closeEvent(self, event):
        if self._worker is not None:
            self._close_requested = True
            self.cancel(); event.ignore()
        else:
            super().closeEvent(event)

    def shutdown(self):
        """Exceptional parent teardown: never release borrowed readers early."""
        if self._worker is not None:
            self._worker.cancel()
            # Exceptional teardown only: keep readers alive until the native call returns.
            while not self._worker.wait(100):
                from PySide6.QtCore import QCoreApplication, QEventLoop
                QCoreApplication.processEvents(QEventLoop.ProcessEventsFlag.ExcludeUserInputEvents)
