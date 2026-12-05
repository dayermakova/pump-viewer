"""Single-flight Qt worker; render and state transitions remain on GUI thread."""
from __future__ import annotations
from dataclasses import dataclass, replace
from collections import OrderedDict, deque
from threading import Event
from pump_viewer.analysis.work import work_scope, checkpoint
import numpy as np
from PySide6.QtCore import QObject, Signal, Slot, QRunnable, QThreadPool, QTimer, Qt, QCoreApplication, QEvent
from .model import compute_bundle

@dataclass(frozen=True)
class ViewerState:
    generation: int = 0
    requested_time_index: int = 0
    displayed_time_index: int | None = None
    primary_layer: int = 0
    data_mode: str = 'head'
    drawdown_range: tuple[float, float] | None = None
    drawdown_scale_mode: str = 'layer'
    drawdown_percentile: float = 100.0
    drawdown_manual_range: tuple[float, float] | None = None
    ve: float = 20.0
    cutaway_enabled: bool = True
    selected_cell: tuple[int, int, int] | None = None
    all_layers: bool = True

class WorkerSignals(QObject):
    ready = Signal(object)
    error = Signal(object, str)

class Task(QRunnable):
    def __init__(self, token, operation, cancel=None):
        super().__init__()
        self.token, self.operation = token, operation
        self.signals = WorkerSignals()
        self.cancel = cancel if cancel is not None else Event()
    def run(self):
        try:
            with work_scope(self.cancel):
                value=self.operation()
                checkpoint()
            self.signals.ready.emit((self.token,value))
        except Exception as exc: self.signals.error.emit(self.token, f'{type(exc).__name__}: {exc}')
        finally: self.operation = None

CACHE_LIMIT_BYTES = 64 * 2 ** 20   # numerical frame data only (V1 stage 3)
PREFETCH_DEPTH = 3


def bundle_nbytes(bundle):
    n = np.asarray(bundle.heads).nbytes + np.asarray(bundle.valid_mask).nbytes
    if bundle.drawdown is not None:
        n += np.ma.getdata(bundle.drawdown).nbytes + np.ma.getmaskarray(bundle.drawdown).nbytes
    return int(n)


class FrameCoordinator(QObject):
    frame_ready = Signal(object)
    error = Signal(str)
    busy_changed = Signal(bool)
    def __init__(self, parent=None):
        super().__init__(parent)
        self.pool = QThreadPool(self)
        self.pool.setMaxThreadCount(1)  # protects ModflowBinaryHeadSource shared seek handle
        self.generation = 0
        self.sequence = 0
        self.active = False
        self.pending = None
        self.cache = OrderedDict()
        self.cache_bytes = 0
        from pump_viewer.io.mapped import cache_limit
        # The frame-cache cap is independent from per-reader layer caches.
        self.cache_limit_bytes = cache_limit(CACHE_LIMIT_BYTES, env="PV_FRAME_CACHE_MIB")
        self.max_cache_bytes = 0
        self.prefetch_queue = deque(maxlen=PREFETCH_DEPTH)
        self.prefetched = 0
        self.pump = self.base = self.mapping = None
        self._tasks = set()
        self._closed = False
        self._active_cancel = None
        self._cached_payload = None
        self._cache_timer = QTimer(self)
        self._cache_timer.setSingleShot(True)
        self._cache_timer.timeout.connect(self._deliver_cached)
    def bind(self, pump, base=None, mapping=None):
        if self.active:
            raise RuntimeError('cannot replace dataset while frame reader is active')
        self.generation += 1
        self.sequence += 1
        self._clear_cache()
        self._cache_timer.stop()
        self._cached_payload = None
        self.pump, self.base, self.mapping = pump, base, mapping
        self.pending = None
        self.prefetch_queue.clear()
    def _clear_cache(self):
        self.cache.clear()
        self.cache_bytes = 0

    def _store(self, index, bundle):
        if index in self.cache:
            self.cache_bytes -= bundle_nbytes(self.cache.pop(index))
        size = bundle_nbytes(bundle)
        if size > self.cache_limit_bytes or self.cache_limit_bytes <= 0:
            return  # oversized frames may be displayed but must not be cached
        self.cache[index] = bundle
        self.cache_bytes += size
        while self.cache_bytes > self.cache_limit_bytes and self.cache:
            _, old = self.cache.popitem(last=False)
            self.cache_bytes -= bundle_nbytes(old)
        self.max_cache_bytes = max(self.max_cache_bytes, self.cache_bytes)

    def prefetch(self, indices):
        """Replace the bounded read-ahead queue (stale entries are dropped)."""
        if self._closed or self.pump is None:
            return
        self.prefetch_queue.clear()
        for i in indices:
            if i not in self.cache and len(self.prefetch_queue) < PREFETCH_DEPTH:
                self.prefetch_queue.append(i)
        self._dispatch()

    def invalidate(self):
        """Invalidate a load immediately, even before the debounce timer fires."""
        self.sequence += 1
        self.pending = None
        if self._active_cancel is not None: self._active_cancel.set()

    def request(self, index):
        if self._closed or self.pump is None: return
        self.sequence += 1
        if self._active_cancel is not None: self._active_cancel.set()
        token = (self.generation, self.sequence, index)
        if index in self.cache:
            bundle = self.cache[index]
            self.cache.move_to_end(index)
            self.pending = None
            # Recheck token after returning to event loop.
            self._queue_cached(token, bundle)
            return
        self.pending = token
        self._dispatch()
    def _queue_cached(self, token, bundle):
        self._cached_payload = (token, bundle)
        self._cache_timer.start(0)

    @Slot()
    def _deliver_cached(self):
        payload, self._cached_payload = self._cached_payload, None
        if payload is not None:
            self._cached(*payload)

    def _cached(self, token, bundle):
        if not self._closed and token[:2] == (self.generation, self.sequence):
            self.frame_ready.emit(replace(bundle, generation=token[0], request_id=token[1]))
    def _dispatch(self):
        if self.active or self._closed: return
        if self.pending is None:
            self._dispatch_prefetch()
            return
        token = self.pending
        self.pending = None
        gen, req, index = token
        if index in self.cache:          # e.g. finished by a read-ahead meanwhile
            self.cache.move_to_end(index)
            self._queue_cached(token, self.cache[index])
            return
        self.active = True
        self.busy_changed.emit(True)
        self._active_cancel=Event()
        task = Task(token, lambda: compute_bundle(self.pump, self.base, self.mapping, index, gen, req),self._active_cancel)
        self._tasks.add(task)
        task.signals.ready.connect(self._complete, Qt.ConnectionType.QueuedConnection)
        task.signals.error.connect(self._failed, Qt.ConnectionType.QueuedConnection)
        self.pool.start(task, 10)  # frame reads ahead of queued full-series scans

    def _dispatch_prefetch(self):
        while self.prefetch_queue and self.prefetch_queue[0] in self.cache:
            self.prefetch_queue.popleft()
        if not self.prefetch_queue or self.pump is None:
            return
        index = self.prefetch_queue.popleft()
        token = (self.generation, -1, index)   # -1: never displayed directly
        self.active = True
        gen = self.generation
        self._active_cancel=Event()
        task = Task(token, lambda: compute_bundle(self.pump, self.base, self.mapping, index, gen, -1),self._active_cancel)
        self._tasks.add(task)
        task.signals.ready.connect(self._complete, Qt.ConnectionType.QueuedConnection)
        task.signals.error.connect(self._failed, Qt.ConnectionType.QueuedConnection)
        self.pool.start(task, 5)
    @Slot(object)
    def _complete(self, payload):
        self._tasks.clear()
        token, bundle = payload
        self.active = False
        self._active_cancel=None
        if not self._closed and token[0] == self.generation:
            self._store(token[2], bundle)
            if token[1] == -1:
                self.prefetched += 1
            elif token[1] == self.sequence:
                self.frame_ready.emit(bundle)
        if token[1] != -1:
            self.busy_changed.emit(False)
        self._dispatch()
    @Slot(object, str)
    def _failed(self, token, message):
        self._tasks.clear()
        self.active = False
        self._active_cancel=None
        if token[1] == -1:          # a failed read-ahead is retried as a normal request later
            self._dispatch()
            return
        if not self._closed and token[:2] == (self.generation, self.sequence):
            self.error.emit(message)
        self.busy_changed.emit(False)
        self._dispatch()
    def quiesce(self):
        """Stop frame requests and join old readers before replacing a reference."""
        self.invalidate()
        self.prefetch_queue.clear()
        self._cache_timer.stop()
        self._cached_payload = None
        self.pool.waitForDone()
        QCoreApplication.removePostedEvents(self, QEvent.Type.MetaCall)
        self._tasks.clear()
        self.active = False
        self._active_cancel = None
        self._clear_cache()

    def shutdown(self):
        self._closed = True
        if self._active_cancel is not None: self._active_cancel.set()
        self._cache_timer.stop()
        self._cached_payload = None
        self.pending = None
        self.prefetch_queue.clear()
        self.pool.waitForDone()
        QCoreApplication.removePostedEvents(self, QEvent.Type.MetaCall)
        self._tasks.clear()
        self.active = False
        self._clear_cache()
        self.pump = self.base = self.mapping = None
