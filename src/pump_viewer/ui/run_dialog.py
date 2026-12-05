"""Run a trusted local solver; all filesystem and subprocess work off the Qt thread."""
from pathlib import Path
from threading import Event, Thread
from collections import deque
from queue import SimpleQueue, Empty
from PySide6.QtCore import QTimer, Qt
from PySide6.QtWidgets import (QDialog,QVBoxLayout,QHBoxLayout,QFormLayout,QLineEdit,QComboBox,QPushButton,QFileDialog,QLabel,QCheckBox,QPlainTextEdit,QSplitter,QWidget,QSizePolicy,QProgressBar)
from PySide6.QtGui import QPixmap
from .disv_dialog import FitImage
from pump_viewer.io.runner import engine
from pump_viewer.io.runner.plot import png_bytes


class RunDialog(QDialog):
    def __init__(self,parent=None,*,project='',pmwin=False,args=None):
        super().__init__(parent); self.setWindowTitle('Run MODFLOW in a working copy'); self.resize(1050,720)
        screen=self.screen()
        if screen is not None:
            area=screen.availableGeometry(); self.resize(min(1050,max(320,area.width()-40)),min(720,max(280,area.height()-70)))
        self.worker=None; self.cancel_event=None; self.result=None; self.messages=SimpleQueue(); self.log_lines=deque(maxlen=4000); self._close_pending=False; self._diag=[]
        outer=QVBoxLayout(self); options=QWidget(); form=QFormLayout(options); form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        self.format=QComboBox(); self.format.addItems(['MODFLOW name file / directory','PMWIN exported MODFLOW-2005']); self.format.setCurrentIndex(int(bool(getattr(args,'pmwin',None) or pmwin))); form.addRow('Input',self.format)
        def field(label,value,folder=False,project_field=False):
            e=QLineEdit(str(value or '')); e.setSizePolicy(QSizePolicy.Policy.Ignored,QSizePolicy.Policy.Fixed); e.setToolTip(e.text()); e.textChanged.connect(e.setToolTip); e.setCursorPosition(0)
            row=QHBoxLayout(); row.addWidget(e,1); b=QPushButton('Browse…'); row.addWidget(b)
            def choose():
                if folder or (project_field and self.format.currentIndex()==1): path=QFileDialog.getExistingDirectory(self,label,e.text())
                else: path,_=QFileDialog.getOpenFileName(self,label,e.text())
                if path: e.setText(path); e.setCursorPosition(0)
            b.clicked.connect(choose); form.addRow(label,row); return e
        self.project=field('Project / NAM',getattr(args,'modflow',None) or getattr(args,'pmwin',None) or project,project_field=True)
        self.namefile=QLineEdit(getattr(args,'namefile',None) or ''); self.namefile.setPlaceholderText('Only for ambiguous project directories'); form.addRow('NAM basename',self.namefile)
        self.exe=field('Solver executable',getattr(args,'exe',None)); self.exe.setPlaceholderText('Auto: mf6 / mf2005 or environment')
        self.work_root=field('Run folder parent',getattr(args,'work_root',None) or str(Path.home()/'PumpViewer-runs'),folder=True)
        self.auto=QCheckBox('Open fresh results after successful calculation'); self.auto.setChecked(True); form.addRow(self.auto)
        outer.addWidget(options); self.options_widget=options
        self.status=QLabel('Choose a local trusted solver. The source project is read only.'); self.status.setWordWrap(True); outer.addWidget(self.status)
        self.progress=QProgressBar(); self.progress.setRange(0,0); self.progress.hide(); outer.addWidget(self.progress)
        split=QSplitter(Qt.Orientation.Horizontal); outer.addWidget(split,1)
        self.log=QPlainTextEdit(); self.log.setReadOnly(True); self.log.document().setMaximumBlockCount(4000); split.addWidget(self.log)
        self.canvas=FitImage(); self.canvas.setText('Waiting for solver diagnostics…'); self.canvas.setMinimumSize(140,120); split.addWidget(self.canvas); split.setSizes([470,550])
        row=QHBoxLayout(); outer.addLayout(row)
        self.start_button=QPushButton('Start calculation'); self.start_button.clicked.connect(self.start); row.addWidget(self.start_button)
        self.cancel_button=QPushButton('Cancel'); self.cancel_button.setEnabled(False); self.cancel_button.clicked.connect(self.cancel); row.addWidget(self.cancel_button)
        self.open_button=QPushButton('Open results'); self.open_button.setEnabled(False); self.open_button.clicked.connect(self.open_result); row.addWidget(self.open_button)
        self.timer=QTimer(self); self.timer.setInterval(150); self.timer.timeout.connect(self.poll)

    def _plot(self,raw):
        pix=QPixmap(); pix.loadFromData(raw,'PNG'); self.canvas.set_image(pix)

    def start(self):
        if self.worker is not None: return
        try:
            spec=engine.plan(self.project.text().strip(),self.exe.text().strip() or None,pmwin=self.format.currentIndex()==1,namefile=self.namefile.text().strip() or None)
            root=self.work_root.text().strip() or None
        except Exception as exc: self.status.setText('Run error: '+str(exc)); return
        self.result=None; self.log.clear(); self.log_lines.clear(); self.messages=SimpleQueue(); self.canvas.clear(); self.canvas.setText('Waiting for solver diagnostics…'); self.cancel_event=Event(); self.open_button.setEnabled(False)
        self.start_button.setEnabled(False); self.cancel_button.setEnabled(True); self.options_widget.setEnabled(False); self.progress.show(); self.status.setText('Preparing working copy…')
        cancel=self.cancel_event; messages=self.messages; lines=self.log_lines
        latest=deque(maxlen=1); self.latest=latest
        # No worker closure captures this QWidget.
        def diagnostics(series):
            trimmed=[dict(s,points=s['points'][-2000:]) for s in series]
            if series:
                try: latest.append(png_bytes(trimmed))
                except Exception as exc: lines.append('Chart warning: '+str(exc))
        def task():
            try:
                result=engine.run(spec,work_root=root,cancel=cancel,on_log=lines.append,on_progress=lambda s:messages.put(('progress',s)),on_diagnostics=diagnostics)
                messages.put(('done',result))
            except Exception as exc: messages.put(('error',str(exc)))
        self.worker=Thread(target=task,daemon=True); self.worker.start(); self.timer.start()

    def poll(self):
        # Atomic deque operations; bounded queue of visible log lines, full log on disk.
        chunk=[]
        for _ in range(500):
            try: chunk.append(self.log_lines.popleft())
            except IndexError: break
        if chunk: self.log.appendPlainText('\n'.join(chunk))
        try: self._plot(self.latest.pop())
        except IndexError: pass
        for _ in range(50):
            try: kind,value=self.messages.get_nowait()
            except Empty: break
            if kind=='progress' and not self.cancel_event.is_set(): self.status.setText(value)
            elif kind in ('done','error'):
                # Thread has finished its filesystem work before emitting terminal message.
                self.worker.join(); self.worker=None; self.timer.stop(); self.progress.hide(); self.start_button.setEnabled(True); self.cancel_button.setEnabled(False); self.options_widget.setEnabled(True)
                remaining=[]
                while self.log_lines:
                    remaining.append(self.log_lines.popleft())
                if remaining: self.log.appendPlainText('\n'.join(remaining))
                if kind=='error': self.status.setText('Run error: '+value)
                else:
                    self.result=value
                    chart=Path(value['workdir'])/'convergence.png'
                    if chart.is_file(): self.canvas.set_image(QPixmap(str(chart)))
                    ok=value['status']=='success' and bool(value.get('viewer_args')); self.open_button.setEnabled(ok)
                    details = [value[key] for key in ('error', 'open_warning', 'cleanup_warning') if value.get(key)]
                    self.status.setText(f"{value['status'].upper()} — {value['workdir']}" + ''.join(f' — {message}' for message in details))
                    if ok and self.auto.isChecked() and not self._close_pending and not self.cancel_event.is_set(): self.open_result()
                if self._close_pending: super().reject()
                break

    def open_result(self):
        try: engine.open_results(self.result)
        except Exception as exc: self.status.setText('Cannot open results: '+str(exc))

    def cancel(self):
        if self.cancel_event is not None: self.cancel_event.set()
        self.cancel_button.setEnabled(False); self.status.setText('Cancelling; waiting for solver exit…')

    def reject(self):
        if self.worker is not None: self._close_pending=True; self.cancel()
        else: super().reject()

    def closeEvent(self,event):
        if self.worker is not None: self._close_pending=True; self.cancel(); event.ignore()
        else: super().closeEvent(event)
