"""Cooperative Qt worker. Workers never touch QWidget or a render window."""
from threading import Event
from PySide6.QtCore import QObject, Signal, Slot, QRunnable, QThreadPool, Qt
from PySide6.QtWidgets import QDialog, QVBoxLayout, QLabel, QPushButton, QProgressBar
from pump_viewer.analysis.work import work_scope, checkpoint, Cancelled


class Signals(QObject):
    progress = Signal(str)
    complete = Signal(object, str, bool)


class Job(QRunnable):
    def __init__(self, operation, cancel=None, dispose=None):
        super().__init__()
        self.operation=operation; self.cancel=cancel or Event(); self.dispose=dispose
        self.signals=Signals()
    @Slot()
    def run(self):
        result=None; error=''; cancelled=False
        try:
            with work_scope(self.cancel,self.signals.progress.emit):
                result=self.operation()
                checkpoint()
        except Exception as exc:
            cancelled=self.cancel.is_set() or isinstance(exc,Cancelled)
            if not cancelled: error=f'{type(exc).__name__}: {exc}'
            if result is not None and self.dispose is not None: self.dispose(result)
            result=None
        finally:
            self.operation=None
            self.signals.complete.emit(result,error,cancelled)


class LoadDialog(QDialog):
    """Modal event loop remains responsive while loading a structured dataset."""
    def __init__(self, parent, operation, dispose):
        super().__init__(parent)
        self.setWindowTitle('Opening model'); self.setMinimumWidth(360)
        self.result_data=None; self.error=''; self.finished_job=False
        self.cancel_event=Event(); self.dispose=dispose
        layout=QVBoxLayout(self); self.label=QLabel('Preparing model…'); layout.addWidget(self.label)
        bar=QProgressBar(); bar.setRange(0,0); layout.addWidget(bar)
        self.button=QPushButton('Cancel'); self.button.clicked.connect(self.cancel); layout.addWidget(self.button)
        self.job=Job(operation,self.cancel_event,dispose)
        self.job.signals.progress.connect(self._progress,Qt.ConnectionType.QueuedConnection)
        self.job.signals.complete.connect(self._complete,Qt.ConnectionType.QueuedConnection)
    def load(self):
        QThreadPool.globalInstance().start(self.job)
        try:
            self.exec()
        finally:
            self.hide()
        if self.error: raise ValueError(self.error)
        return self.result_data
    @Slot(str)
    def _progress(self,text):
        if not self.cancel_event.is_set(): self.label.setText(text)
    @Slot()
    def cancel(self):
        self.cancel_event.set(); self.button.setEnabled(False); self.label.setText('Cancelling at next safe checkpoint…')
    def reject(self):
        if self.finished_job: super().reject()
        else: self.cancel()
    def closeEvent(self,event):
        if not self.finished_job: self.cancel(); event.ignore()
        else: super().closeEvent(event)
    @Slot(object,str,bool)
    def _complete(self,result,error,cancelled):
        self.finished_job=True
        if cancelled or self.cancel_event.is_set():
            if result is not None: self.dispose(result)
            self.result_data=None
        else:
            self.result_data=result; self.error=error
        self.job=None
        self.hide()
        self.done(QDialog.DialogCode.Accepted)


def run_load_dialog(parent, operation, dispose, *, title='Opening model'):
    dialog = LoadDialog(parent, operation, dispose)
    dialog.setWindowTitle(title)
    try:
        return dialog.load()
    finally:
        # The nested event loop has returned. Destroy the native window now,
        # rather than leaving a deferred deletion behind VTK initialization.
        import shiboken6
        if shiboken6.isValid(dialog):
            dialog.hide()
            shiboken6.delete(dialog)


def load_scenario(parent, operation):
    def dispose(result):
        for ds in result[:2]:
            if ds is not None: ds.close()
    return run_load_dialog(parent, operation, dispose)
