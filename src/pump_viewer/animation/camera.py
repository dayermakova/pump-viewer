"""Camera orbit maths: the model and focal point stay fixed, only the camera moves.

Angles are unwrapped (start + signed sweep), so crossing 0/360° never causes an
unintended full turn. Distance to the focal point and the elevation stay constant.
"""
from __future__ import annotations
from dataclasses import dataclass
import math
import numpy as np

ORBIT_ANGLES = (30, 60, 90, 180, 360)


def ease_in_out(u):
    """Smoothstep easing on [0, 1] (zero velocity at both ends)."""
    u = min(max(float(u), 0.0), 1.0)
    return u * u * (3.0 - 2.0 * u)


def spherical(position, focal):
    """(distance, azimuth°, elevation°) of a camera position around a focal point (Z up)."""
    d = np.asarray(position, float) - np.asarray(focal, float)
    r = float(np.linalg.norm(d))
    az = math.degrees(math.atan2(d[1], d[0]))
    el = math.degrees(math.asin(max(-1.0, min(1.0, d[2] / r)))) if r > 0 else 0.0
    return r, az, el


@dataclass(frozen=True)
class OrbitSpec:
    focal: tuple                # fixed focal point (display coordinates)
    distance: float             # fixed camera distance
    start_azimuth: float        # degrees, counter-clockwise from +X
    angle: float = 60.0         # sweep in degrees (positive)
    elevation: float = 35.0     # degrees above the horizontal
    duration: float = 12.0      # seconds
    clockwise: bool = True
    easing: bool = True
    loop: bool = False
    end_azimuth: float | None = None   # explicit 'Set current view as end' (shortest signed arc)
    # V1 stage 8 (ANIM-06): elevation of the current view; the orbit eases from it to
    # `elevation` together with the azimuth, so Play never jumps (e.g. 29.5° -> 35°).
    start_elevation: float | None = None

    @classmethod
    def from_camera(cls, position, focal, **kw):
        r, az, el = spherical(position, focal)
        kw.setdefault('elevation', el)
        kw.setdefault('start_elevation', el)
        return cls(tuple(map(float, focal)), r, az, **kw)

    @property
    def sweep(self):
        """Signed sweep in degrees (negative = clockwise seen from above)."""
        if self.end_azimuth is not None:
            d = (self.end_azimuth - self.start_azimuth + 180.0) % 360.0 - 180.0
            if d == 0:
                d = -360.0 if self.clockwise else 360.0
            return d
        return -abs(self.angle) if self.clockwise else abs(self.angle)


def orbit_progress(frame, n_frames):
    """Export convention (stage 8): channel progress u = i / (N - 1), so frame 0 is the
    exact start view and frame N-1 the exact end view, independent of FPS rounding."""
    return 0.0 if n_frames <= 1 else min(max(frame / (n_frames - 1), 0.0), 1.0)


def orbit_pose(spec, anim_time):
    """(position, focal, view_up, azimuth°) at animation time; deterministic."""
    T = max(spec.duration, 1e-9)
    if spec.loop:
        u = (anim_time % (2 * T)) / T
        u = u if u <= 1.0 else 2.0 - u            # ping-pong: no jump back to the start
    else:
        u = min(max(anim_time / T, 0.0), 1.0)
    w = ease_in_out(u) if spec.easing else u
    az = spec.start_azimuth + spec.sweep * w     # unwrapped
    el0 = spec.elevation if spec.start_elevation is None else spec.start_elevation
    a, e = math.radians(az), math.radians(el0 + (spec.elevation - el0) * w)
    f = np.asarray(spec.focal, float)
    pos = f + spec.distance * np.array([math.cos(e) * math.cos(a), math.cos(e) * math.sin(a), math.sin(e)])
    return pos, f, (0.0, 0.0, 1.0), az
