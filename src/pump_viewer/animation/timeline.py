"""Deterministic animation timeline: frame number -> channel states.

Channels are independent: model playback (saved head steps), particles and
camera each map the SAME animation time to their own state. Stage 8 (video
export) renders any frame from this without depending on interactive FPS.
"""
from __future__ import annotations
from dataclasses import dataclass, field
import math


@dataclass
class Timeline:
    duration: float                       # seconds of animation
    fps: float = 25.0
    model_steps: int | None = None        # number of saved head steps (None = model playback off)
    model_seconds_per_step: float = 0.2
    loop_model: bool = False
    channels: dict = field(default_factory=dict)
    # Stage 8 export: spread the M selected saved steps over the N frames,
    # j_i = floor(i (M-1) / (N-1)); every saved step appears, none is interpolated.
    spread: bool = False

    @property
    def n_frames(self):
        return max(1, int(math.floor(self.duration * self.fps + 1e-9)) + 1)

    def time_of(self, frame):
        return min(max(int(frame), 0), self.n_frames - 1) / self.fps

    def frame_of(self, anim_time):
        return min(max(int(math.floor(anim_time * self.fps + 1e-9)), 0), self.n_frames - 1)

    def model_index(self, anim_time):
        if not self.model_steps:
            return None
        i = int(math.floor(anim_time / self.model_seconds_per_step + 1e-9))
        return i % self.model_steps if self.loop_model else min(i, self.model_steps - 1)

    def spread_index(self, frame):
        return spread_index(frame, self.n_frames, self.model_steps or 1)

    def state(self, frame):
        t = self.time_of(frame)
        mi = self.spread_index(frame) if (self.spread and self.model_steps) else self.model_index(t)
        out = {'frame': int(frame), 'anim_time': t, 'model_index': mi}
        for name, fn in self.channels.items():
            out[name] = fn(t)
        return out


def spread_index(frame, n_frames, n_steps):
    """Saved-step index (0..M-1) for output frame i of N: floor(i (M-1) / (N-1))."""
    n_frames, n_steps, i = int(n_frames), int(n_steps), int(frame)
    if n_steps <= 1:
        return 0
    if n_frames < n_steps:
        raise ValueError(f'{n_frames} frames cannot show {n_steps} saved steps')
    i = min(max(i, 0), n_frames - 1)
    return (i * (n_steps - 1)) // (n_frames - 1)
