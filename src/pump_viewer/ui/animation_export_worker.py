"""Background animation export (V1 stage 8).

The export runs in a separate worker *process* (the headless CLI, plain
PyVista off-screen Plotter, its own VTK context). The GUI only freezes an
ExportSpec to JSON at launch and reads JSON progress lines from stdout, so the
main window stays responsive and later GUI changes cannot leak into the video.
Cancel = SIGTERM: the worker stops after the current frame, aborts the encoder
and removes partial files (nothing is published under the final name).
"""
from __future__ import annotations
import json
import os
import sys
import tempfile
from pathlib import Path

from PySide6.QtCore import QObject, QProcess, Signal

RUNNER = 'import sys; from pump_viewer.cli import main; sys.exit(main())'


def worker_command(spec, source):
    """argv for the worker process. ``source``: dict(pmwin|modflow, baseline)."""
    if getattr(sys, 'frozen', False):
        args = [sys.executable]               # frozen bundle: the executable IS the CLI (no `-c`)
    else:
        args = [sys.executable, '-c', RUNNER]
    if source.get('pmwin'):
        args += ['--pmwin', str(source['pmwin'])]
    elif source.get('modflow'):
        args += ['--modflow', str(source['modflow'])]
    else:
        raise ValueError('Model source paths are unknown; open the model from the command line')
    if source.get('baseline'):
        args += ['--baseline', str(source['baseline'])]
    return args


class AnimationExportWorker(QObject):
    progress = Signal(dict)
    finished = Signal(str, str)      # result (completed|cancelled|failed), message

    def __init__(self, parent=None):
        super().__init__(parent)
        self.proc = None
        self.output = None
        self._cancel_requested = False
        self.spec_file = None
        self.result = None
        self._stderr = ''
        self._buffer = b''

    @property
    def running(self):
        return self.proc is not None and self.proc.state() != QProcess.NotRunning

    def start(self, spec, source):
        if self.running:
            raise RuntimeError('An export is already running')
        fd, name = tempfile.mkstemp(prefix='pv_anim_', suffix='.json')
        with os.fdopen(fd, 'w', encoding='utf-8') as fh:
            fh.write(spec.to_json())
        self.spec_file = name
        self.output = Path(spec.output)
        # EXP-06: portable cancel = a flag file the worker polls (Windows has no SIGTERM for console
        # processes; QProcess.terminate() there only posts WM_CLOSE).
        self.cancel_file = Path(name).with_suffix('.cancel')
        self.cancel_file.unlink(missing_ok=True)
        argv = worker_command(spec, source) + ['--animation-spec', name, '--animation-progress',
                                               '--animation-cancel-file', str(self.cancel_file)]
        self.result, self._stderr, self._buffer = None, '', b''
        self._cancel_requested = False
        self.proc = QProcess(self)
        env = self.proc.processEnvironment()
        if env.isEmpty():
            from PySide6.QtCore import QProcessEnvironment
            env = QProcessEnvironment.systemEnvironment()
        env.remove('QT_QPA_PLATFORM')        # worker never touches Qt
        self.proc.setProcessEnvironment(env)
        self.proc.readyReadStandardOutput.connect(self._read)
        self.proc.readyReadStandardError.connect(
            lambda: setattr(self, '_stderr', self._stderr + bytes(self.proc.readAllStandardError()).decode('utf-8', 'replace')))
        self.proc.finished.connect(self._done)
        self.proc.errorOccurred.connect(self._error)
        self.proc.start(argv[0], argv[1:])

    def _read(self):
        self._buffer += bytes(self.proc.readAllStandardOutput())
        *lines, self._buffer = self._buffer.split(b'\n')
        for line in lines:
            try:
                msg = json.loads(line.decode('utf-8'))
            except ValueError:
                continue
            if 'done' in msg:
                self.result = msg['done']
                if msg.get('error'):
                    self._stderr += str(msg['error'])
            else:
                self.progress.emit(msg)

    def _error(self, err):
        if err == QProcess.FailedToStart:
            self._finish('failed', 'Could not start the export worker process')

    def _done(self, code, _status):
        self._read()
        result = self.result or {0: 'completed', 4: 'cancelled'}.get(code, 'failed')
        if self._cancel_requested and result != 'completed':
            # terminated before/while starting: still a cancel, and never leave partial files
            result = 'cancelled'
            remove_partials(self.output)
        msg = self._stderr.strip().splitlines()[-1] if self._stderr.strip() else ''
        self._finish(result, msg)

    def _finish(self, result, msg):
        if self.spec_file:
            Path(self.spec_file).unlink(missing_ok=True)
            self.spec_file = None
        if getattr(self, 'cancel_file', None) is not None:
            self.cancel_file.unlink(missing_ok=True)
        self.result = result
        self.finished.emit(result, msg)

    def _request_cancel(self):
        self._cancel_requested = True
        try:
            self.cancel_file.write_text('cancel', encoding='utf-8')
        except (OSError, AttributeError):
            pass
        if os.name != 'nt':
            self.proc.terminate()             # POSIX: SIGTERM as well (same graceful handler)

    def cancel(self):
        """Graceful: cancel file (+ SIGTERM on POSIX) -> the worker aborts the encoder, kills FFmpeg and
        removes partial files; the previous output under the final name is never touched."""
        if self.running:
            self._request_cancel()

    def shutdown(self, timeout_ms=5000):
        """Called when the app closes: cancel, wait, then kill as last resort."""
        if not self.running:
            return
        self._request_cancel()
        if not self.proc.waitForFinished(timeout_ms):
            self.proc.kill()
            self.proc.waitForFinished(2000)
            remove_partials(self.output)


def remove_partials(output):
    """Delete what a killed worker may leave behind (never the final file name)."""
    import shutil
    output = Path(output)
    for suffix in ('.partial.mp4', '.partial.gif', '.partial'):
        p = output.with_name(output.name + suffix)
        if p.is_dir():
            shutil.rmtree(p, ignore_errors=True)
        elif p.exists():
            p.unlink(missing_ok=True)
    for d in output.parent.glob('pv_gif_*'):           # GIF frame cache of a killed worker
        if d.is_dir():
            shutil.rmtree(d, ignore_errors=True)
        elif p.exists():
            p.unlink(missing_ok=True)
