"""One numerical-export thread; no widgets, renderers, or video encoder."""
from threading import Event

from PySide6.QtCore import QThread, Signal

from pump_viewer.analysis.work import Cancelled
from pump_viewer.export.vtk_timeseries import export_vtk_timeseries


class VTKExportWorker(QThread):
    progress = Signal(object)

    def __init__(self, dataset, spec, *, baseline=None, mapping=None, parent=None):
        super().__init__(parent)
        self.dataset, self.spec = dataset, spec
        self.baseline, self.mapping = baseline, mapping
        self.cancel_event = Event()
        self.result = None
        self.error = ''
        self.cancelled = False

    def cancel(self):
        self.cancel_event.set()

    def run(self):
        try:
            self.result = export_vtk_timeseries(self.dataset, self.spec,
                baseline=self.baseline, mapping=self.mapping,
                progress=self.progress.emit, cancel=self.cancel_event)
        except Cancelled:
            self.cancelled = True
        except Exception as exc:
            self.error = f'{type(exc).__name__}: {exc}'
        # Do not reinterpret a successful publication as cancelled if a late
        # click arrived after the exporter committed the output directory.
