"""Cooperative worker checkpoints; no Qt dependency in readers/algorithms."""
from contextlib import contextmanager
from contextvars import ContextVar
from threading import Event


class Cancelled(RuntimeError):
    pass


_current = ContextVar('pv_work', default=None)


@contextmanager
def work_scope(cancel=None, progress=None):
    token = _current.set((cancel, progress))
    try:
        checkpoint()
        yield
    finally:
        _current.reset(token)


def checkpoint(stage=None):
    state = _current.get()
    if state is None:
        return
    cancel, progress = state
    if cancel is not None and cancel.is_set():
        raise Cancelled('Operation cancelled')
    if stage is not None and progress is not None:
        progress(stage)
