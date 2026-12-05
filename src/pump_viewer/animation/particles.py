"""Particle positions along already-traced stage-J pathlines (no new tracking).

Positions are interpolated in PHYSICAL model coordinates (X, Y, Z); vertical
exaggeration and world transforms are display concerns applied elsewhere.
Backward pathlines are replayed in the direction of water flow (reversed vertex
order, reversed cumulative time). A particle never moves past the stored end of
its pathline; with Loop it re-appears at the start without a connecting segment.
"""
from __future__ import annotations
from dataclasses import dataclass
import numpy as np

ILLUSTRATIVE = 'illustrative'
TRAVEL_TIME = 'travel_time'
ILLUSTRATIVE_LABEL = 'Illustrative particle motion'
TRAVEL_TIME_LABEL = 'Estimated travel time — frozen flow field'
FROZEN_LABEL = 'Illustrative particles — pathlines calculated at TOTIM {totim:g} {unit}'
COUNT_PRESETS = (25, 50, 100, 200, 500)
TRAIL_PRESETS = {'Short': 0.6, 'Medium': 1.2, 'Long': 2.4}   # trail duration, animation seconds
MAX_PARTICLES = 500
TRAIL_SAMPLES = 8


def flow_order(points, times, direction):
    """Vertices and cumulative travel times ordered along the WATER flow.

    Forward paths are stored downstream already. Backward paths are stored from
    the seed (e.g. a drain) upstream; water flows the other way, so the order is
    reversed and the time is re-measured from the upstream end: t' = T - t.
    """
    pts = np.asarray(points, dtype=float)
    t = None if times is None else np.asarray(times, dtype=float)
    if direction == 'backward':
        pts = pts[::-1].copy()
        if t is not None:
            t = (t[-1] - t)[::-1].copy()
    return pts, t


@dataclass(frozen=True)
class PathTrack:
    """One pathline prepared for animation (physical coordinates, flow order)."""
    points: np.ndarray          # (n, 3) model X, Y, Z
    s: np.ndarray               # cumulative length, s[0] = 0
    t: np.ndarray | None        # cumulative estimated travel time, t[0] = 0 (None = unavailable)
    direction: str
    status: str
    source_index: int           # index of the stage-J path

    @property
    def length(self):
        return float(self.s[-1])

    @property
    def travel_time(self):
        return None if self.t is None else float(self.t[-1])

    @classmethod
    def from_path(cls, path, index=0):
        times = getattr(path, 'point_times', None)
        pts, t = flow_order(path.points, times, path.direction)
        seg = np.linalg.norm(np.diff(pts, axis=0), axis=1)
        s = np.concatenate([[0.0], np.cumsum(seg)])
        if t is not None and (len(t) != len(pts) or not np.all(np.isfinite(t)) or np.any(np.diff(t) < -1e-12)):
            t = None
        return cls(pts, s, t, path.direction, path.status, index)

    def at_length(self, d):
        """Position at arc length d (clamped to [0, L]); zero-length segments are skipped."""
        d = np.clip(np.asarray(d, dtype=float), 0.0, self.length)
        return _interp(self.s, self.points, d)

    def at_time(self, tau):
        if self.t is None:
            raise ValueError('per-segment travel time unavailable')
        tau = np.clip(np.asarray(tau, dtype=float), 0.0, self.travel_time)
        return _interp(self.t, self.points, tau)


def _interp(key, pts, q):
    """Piecewise-linear interpolation of 3-D points on a non-decreasing key."""
    q = np.atleast_1d(q)
    if key[-1] <= 0:
        return np.repeat(pts[:1], len(q), axis=0)
    i = np.searchsorted(key, q, side='right') - 1
    i = np.clip(i, 0, len(key) - 2)
    k0, k1 = key[i], key[i + 1]
    span = k1 - k0
    w = np.where(span > 0, (q - k0) / np.where(span > 0, span, 1.0), 1.0)
    return pts[i] + (pts[i + 1] - pts[i]) * w[:, None]


class ParticleAnimation:
    """Deterministic particle state as a pure function of animation time.

    mode ILLUSTRATIVE: constant demo speed along arc length (not physical).
    mode TRAVEL_TIME: position from cumulative estimated travel time; the
    acceleration factor maps model time units per animation second.
    """

    def __init__(self, paths, *, count=100, mode=ILLUSTRATIVE, speed=1.0, loop=True,
                 trail_seconds=TRAIL_PRESETS['Short'], cycle_seconds=12.0, seed=0):
        self.tracks = [PathTrack.from_path(p, i) for i, p in enumerate(paths)]
        self.tracks = [t for t in self.tracks if len(t.points) > 1 and t.length > 0]
        from .style import seed_layer
        paths = list(paths)
        self.track_layer = np.array([seed_layer(paths[t.source_index]) for t in self.tracks], dtype=int)
        self.count = int(min(max(count, 0), MAX_PARTICLES))
        self.mode = mode
        self.speed = float(speed)
        self.loop = bool(loop)
        self.trail_seconds = float(trail_seconds)
        self.cycle_seconds = float(cycle_seconds)
        if mode == TRAVEL_TIME and not self.travel_time_available:
            raise ValueError('Estimated travel time unavailable: no per-segment times on these pathlines')
        n = len(self.tracks)
        rng = np.random.default_rng(seed)
        # Particles distributed over paths: round-robin when there are more particles than paths,
        # otherwise evenly spaced over the WHOLE path list (not the first `count` records).
        if not n:
            self.owner = np.zeros(0, dtype=int)
        elif self.count >= n:
            self.owner = np.arange(self.count) % n
        else:
            self.owner = np.floor((np.arange(self.count) + 0.5) * n / self.count).astype(int)
        per = np.bincount(self.owner, minlength=n) if n else np.zeros(0, dtype=int)
        rank = np.zeros(self.count)
        for p in range(n):
            idx = np.flatnonzero(self.owner == p)
            rank[idx] = (np.arange(len(idx)) + rng.uniform(0, 1)) / max(per[p], 1)
        self.phase = rank % 1.0
        lengths = np.array([t.length for t in self.tracks]) if n else np.zeros(0)
        # Illustrative: the longest path is crossed in cycle_seconds at speed 1.0.
        self.demo_speed = (float(lengths.max()) / self.cycle_seconds) if n else 0.0
        times = np.array([t.travel_time or 0.0 for t in self.tracks]) if n else np.zeros(0)
        # Travel time: the longest travel time is crossed in cycle_seconds at speed 1.0.
        self.time_per_second = (float(times.max()) / self.cycle_seconds) if n and times.max() > 0 else 0.0

    @property
    def travel_time_available(self):
        return bool(self.tracks) and all(t.t is not None for t in self.tracks)

    @property
    def acceleration(self):
        """Model time units shown per animation second (travel-time mode)."""
        return self.time_per_second * self.speed

    def _progress(self, anim_time):
        """Per-particle (key value, alive) for scalar animation time."""
        out = np.zeros(self.count); alive = np.ones(self.count, dtype=bool)
        for p, track in enumerate(self.tracks):
            idx = np.flatnonzero(self.owner == p)
            if not len(idx):
                continue
            if self.mode == TRAVEL_TIME:
                total = track.travel_time; rate = self.acceleration
            else:
                total = track.length; rate = self.demo_speed * self.speed
            if total <= 0:
                continue
            # Phase offsets spread particles over one cycle of THEIR path.
            raw = anim_time * rate + self.phase[idx] * total
            # Loop: wrap to the start. No loop: stop at the stored end (never beyond).
            out[idx] = np.mod(raw, total) if self.loop else np.minimum(raw, total)
        return out, alive

    def positions(self, anim_time):
        """(count, 3) physical positions and the owning path index, deterministic."""
        key, _ = self._progress(float(anim_time))
        pos = np.empty((self.count, 3))
        for p, track in enumerate(self.tracks):
            idx = np.flatnonzero(self.owner == p)
            if len(idx):
                pos[idx] = track.at_time(key[idx]) if self.mode == TRAVEL_TIME else track.at_length(key[idx])
        return pos, self.owner.copy()

    def trails(self, anim_time, samples=TRAIL_SAMPLES):
        """Short trails: list of (count, m, 3) sample positions, oldest first, plus a mask.

        A trail is cut where the particle looped (key decreased) so no segment ever
        joins the end of a pathline to its start, and never extends before t = 0.
        """
        ts = anim_time - self.trail_seconds * np.linspace(1.0, 0.0, samples)
        keys = np.stack([self._progress(max(float(t), 0.0))[0] for t in ts], axis=1)   # (count, m)
        pts = np.empty((self.count, samples, 3))
        for p, track in enumerate(self.tracks):
            idx = np.flatnonzero(self.owner == p)
            if len(idx):
                flat = keys[idx].ravel()
                xyz = track.at_time(flat) if self.mode == TRAVEL_TIME else track.at_length(flat)
                pts[idx] = xyz.reshape(len(idx), samples, 3)
        valid = np.ones((self.count, samples), dtype=bool)
        # Invalidate samples older than a wrap: keep only the monotone tail ending now.
        dec = np.diff(keys, axis=1) < -1e-12
        for c in np.flatnonzero(dec.any(axis=1)):
            last = np.flatnonzero(dec[c])[-1]
            valid[c, :last + 1] = False
        valid[:, ts < 0] = False
        valid[:, -1] = True
        return pts, valid

    def trail_polydata_arrays(self, anim_time, samples=TRAIL_SAMPLES):
        """Points and VTK-style line connectivity for all trails (one batch)."""
        pts, valid = self.trails(anim_time, samples)
        points, lines, start = [], [], 0
        for c in range(self.count):
            v = np.flatnonzero(valid[c])
            if len(v) < 2:
                continue
            seg = pts[c, v]
            points.append(seg)
            lines.append(np.r_[len(seg), np.arange(start, start + len(seg))])
            start += len(seg)
        if not points:
            return np.zeros((0, 3)), np.zeros(0, dtype=np.int64)
        return np.concatenate(points), np.concatenate(lines).astype(np.int64)

    def particle_layers(self):
        """0-based seed layer of each particle (for per-layer colours)."""
        return self.track_layer[self.owner] if len(self.owner) else np.zeros(0, dtype=int)

    def trail_arrays(self, anim_time, samples=TRAIL_SAMPLES):
        """Trails with per-vertex age (0 oldest .. 1 newest) and seed layer, for fading trails."""
        pts, valid = self.trails(anim_time, samples)
        layers = self.particle_layers()
        age_row = np.linspace(0.0, 1.0, samples)
        points, lines, ages, lay, start = [], [], [], [], 0
        for c in range(self.count):
            v = np.flatnonzero(valid[c])
            if len(v) < 2:
                continue
            points.append(pts[c, v]); ages.append(age_row[v]); lay.append(np.full(len(v), layers[c]))
            lines.append(np.r_[len(v), np.arange(start, start + len(v))]); start += len(v)
        if not points:
            return np.zeros((0, 3)), np.zeros(0, dtype=np.int64), np.zeros(0), np.zeros(0, dtype=int)
        return (np.concatenate(points), np.concatenate(lines).astype(np.int64),
                np.concatenate(ages), np.concatenate(lay))
