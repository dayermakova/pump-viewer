"""Time playback over the saved TOTIM steps (V1 stage 3).

Non-blocking: a QTimer (injectable for tests) ticks at the chosen speed; the
controller asks the window to show a saved step and waits for the window to
report the step as *displayed* before it advances. The playback position is
therefore always the step whose data are on screen, never a requested one.

If rendering is slower than the chosen speed, the target step follows the
wall clock and intermediate steps are skipped (counted in ``dropped``); the
last step of a sequence is always displayed.
"""
from __future__ import annotations
import time
from PySide6.QtCore import QObject, QTimer, Signal

SPEEDS = (1, 2, 5, 10)
STOPPED, PLAYING, PAUSED, BUFFERING = 'Stopped', 'Playing', 'Paused', 'Buffering'


class PlaybackController(QObject):
    state_changed = Signal(str)
    request_index = Signal(int)      # window: show this saved step
    prefetch_indices = Signal(object)  # window: read ahead these steps

    def __init__(self, parent=None, *, timer=None, clock=None):
        super().__init__(parent)
        self.timer = timer if timer is not None else QTimer(self)
        self.timer.timeout.connect(self._tick)
        self.clock = clock or time.perf_counter
        self.n_frames = 0
        self.position = 0            # last displayed step
        self.speed = 5
        self.loop = False
        self.state = STOPPED
        self._waiting = None         # requested, not yet displayed
        self._anchor = None          # (clock, step) for wall-clock targets
        self.displayed = 0
        self.dropped = 0
        self.latencies = []
        self._requested_at = None
        self._set_interval()

    # -- configuration ----------------------------------------------------
    def _set_interval(self):
        self.timer.setInterval(max(1, int(round(1000 / self.speed))))

    def set_speed(self, speed):
        if speed not in SPEEDS:
            raise ValueError(f'speed must be one of {SPEEDS}')
        self.speed = speed
        self._set_interval()
        if self.state in (PLAYING, BUFFERING):
            self._anchor = (self.clock(), self.position)

    def set_loop(self, loop):
        self.loop = bool(loop)

    def bind(self, n_frames, position=0):
        """New project: stop and keep the given position."""
        self._halt(STOPPED)
        self.n_frames = int(n_frames)
        self.position = max(0, min(int(position), max(self.n_frames - 1, 0)))

    @property
    def can_play(self):
        return self.n_frames > 1

    @property
    def active(self):
        return self.state in (PLAYING, BUFFERING)

    def reset_stats(self):
        self.displayed = self.dropped = 0
        self.latencies = []

    # -- commands -----------------------------------------------------------
    def play(self):
        if not self.can_play or self.active:
            return
        if self.position >= self.n_frames - 1 and not self.loop:
            self.position = 0          # replay from the start after a finished run
            self._request(0)
        self._anchor = (self.clock(), self.position)
        self._set_state(PLAYING)
        self.timer.start()

    def pause(self):
        if self.active:
            self._halt(PAUSED)

    def toggle(self):
        self.pause() if self.active else self.play()

    def stop(self):
        was = self.n_frames > 0
        self._halt(STOPPED)
        if was:
            self._request(0)

    def step(self, delta):
        """Previous / next saved step; pauses playback; clamps at the ends."""
        if self.n_frames == 0:
            return
        if self.active:
            self._halt(PAUSED)
        target = max(0, min(self.n_frames - 1, self.position + int(delta)))
        if target != self.position:
            self._request(target)

    def manual_seek(self, index):
        """User moved the TOTIM slider: playback pauses, the window loads the step."""
        if self.active:
            self._halt(PAUSED)
        self.position = int(index)

    def interrupt(self):
        """Project / data mode / layer change: stop playing, keep time."""
        if self.active:
            self._halt(PAUSED)

    def fail(self, message):
        self._halt(STOPPED)
        self.state_changed.emit(f'Error | playback stopped: {message}')

    def shutdown(self):
        self.timer.stop()
        self._waiting = None
        self.state = STOPPED

    # -- window feedback ----------------------------------------------------
    def frame_displayed(self, index):
        """The window rendered ``index`` (the only source of truth for the position)."""
        index = int(index)
        self.position = index
        if self._waiting is not None and index == self._waiting:
            if self._requested_at is not None:
                self.latencies.append(self.clock() - self._requested_at)
            self._waiting = None
            self.displayed += 1
        if self.state == BUFFERING:
            self._set_state(PLAYING)
        if self.active:
            if index >= self.n_frames - 1 and not self.loop:
                self._halt(PAUSED, finished=True)
                return
            nxt = [(index + k) % self.n_frames if self.loop else index + k for k in (1, 2, 3)]
            self.prefetch_indices.emit([i for i in nxt if 0 <= i < self.n_frames])

    # -- internals ----------------------------------------------------------
    def _request(self, index):
        self._waiting = int(index)
        self._requested_at = self.clock()
        self.request_index.emit(int(index))

    def _target(self):
        t0, start = self._anchor
        return start + int((self.clock() - t0) * self.speed + 1e-9)

    def _tick(self):
        if not self.active:
            self.timer.stop()
            return
        if self._waiting is not None:
            if self.state != BUFFERING:
                self._set_state(BUFFERING)
            return
        last = self.n_frames - 1
        target = max(self._target(), self.position + 1)
        if target > last:
            if self.position < last:
                target = last                         # the last step is always shown
            elif self.loop:
                self._anchor = (self.clock(), 0)      # wrap: first step follows the last
                target = 0
            else:
                target = last
        if target > self.position + 1:
            self.dropped += target - self.position - 1
        self._request(target)

    def _halt(self, state, finished=False):
        self.timer.stop()
        self._waiting = None        # Pause keeps the last *displayed* step; the window drops in-flight reads
        self._set_state(state, force=finished)

    def _set_state(self, state, force=False):
        if state != self.state or force:
            self.state = state
            self.state_changed.emit(state)
