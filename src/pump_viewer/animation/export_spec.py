"""Animation export contract (V1 stage 8). Pure Python, no Qt/VTK.

An ExportSpec is frozen at launch: later changes in the main window cannot
affect a running export. Frame count and the model-step mapping follow the
brief exactly: N = round(D · FPS), t_i = i / FPS, j_i = floor(i (M-1) / (N-1)).
"""
from __future__ import annotations
from dataclasses import dataclass, asdict, field, replace
import json

from .timeline import spread_index
from .particles import ILLUSTRATIVE, TRAVEL_TIME

VIEWS = ('map', '3d', 'combined')
FORMATS = ('mp4', 'gif', 'png')
RESOLUTIONS = {'720p': (1280, 720), '1080p': (1920, 1080)}
# 9.6C: small CLI-only size for short platform smoke tests (not offered in the GUI dialog)
TEST_RESOLUTIONS = {'360p': (640, 360)}
FRAME_RATES = (15, 24, 30)

PRESENTATION = dict(pathline_opacity=0.15, pathline_width=1.0, particle_count=100, particle_size=6.0,
                    trail='Short', block_opacity=0.30, observations=False, orbit_angle=60.0,
                    background='white', max_pathlines=32, trail_seconds=0.4, final_hold=1.0)
HOLDS = (0.0, 1.0, 2.0)
COLOR_MODES = ('field', 'geometry')


class ExportError(ValueError):
    """Invalid or incompatible export settings (shown to the user verbatim)."""


@dataclass(frozen=True)
class ExportSpec:
    output: str
    view: str = '3d'
    fmt: str = 'mp4'
    width: int = 1920
    height: int = 1080
    fps: int = 24
    duration: float = 10.0
    mode: str = 'drawdown'              # head | drawdown
    layer: int = 0                      # 0-based selected layer (map + label)
    all_layers: bool = True             # 3D: all layers or selected only
    ve: float = 20.0
    cutaway: bool = True
    block_opacity: float = 1.0
    # model time channel (indices into the saved time axis, inclusive)
    model_time: bool = False
    start_index: int = 0
    end_index: int = 0
    fixed_index: int | None = None      # displayed step when model time is off
    # colour scale (fixed for the whole export)
    clim: tuple | None = None
    scale_strategy: str = 'layer, all saved times'
    # camera channel
    camera: bool = False
    orbit_angle: float = 60.0
    orbit_elevation: float = 35.0
    orbit_clockwise: bool = True
    orbit_easing: bool = True
    orbit_duration: float | None = None  # seconds; None = whole export
    camera_start: tuple | None = None   # (position, focal, up) at launch; None = default view
    # particle channel
    particles: bool = False
    particle_mode: str = ILLUSTRATIVE
    particle_count: int = 100
    particle_size: float = 6.0
    trail_seconds: float = 0.6
    particle_speed: float = 1.0
    particle_seed: int = 0
    reference_index: int | None = None  # saved step of the frozen flow field (explicit)
    particle_layers: tuple = (0,)
    porosity: float | None = None       # None = project / assumed default
    pathline_opacity: float = 0.4
    pathline_width: float = 1.5
    preset: str = 'custom'
    # V1 stage 9.4/9.5 visual contract (shared with the GUI via animation.style)
    particle_style: str = 'scientific'  # scientific | presentation
    max_pathlines: int | None = None    # displayed reference lines; None = all calculated
    display_layers: tuple | None = None # seed layers drawn (0-based); None = all seed layers
    show_pathlines: bool = True
    trail_opacity: float = 0.85
    color_mode: str = 'field'           # 3D: field (quantitative) | geometry (layer number)
    layer_visible: tuple | None = None  # per model layer, None = all visible
    layer_opacity: tuple | None = None  # per model layer, None = block_opacity everywhere
    final_hold: float = 0.0             # s of the final saved step inside the duration (0/1/2)
    unified: bool = True                # single-title combined template (9.5)
    ffmpeg_path: str | None = None
    crf: int = 19
    extra: dict = field(default_factory=dict)

    # -- derived ---------------------------------------------------------------------
    @property
    def n_frames(self):
        return int(round(self.duration * self.fps))

    @property
    def n_steps(self):
        return (self.end_index - self.start_index + 1) if self.model_time else 1

    def time_of(self, frame):
        return frame / self.fps

    def model_index(self, frame):
        """Saved-step index shown in output frame i (absolute index on the time axis)."""
        if not self.model_time:
            return self.fixed_index if self.fixed_index is not None else self.end_index
        active = self.n_frames - self.hold_frames          # final hold is inside the duration
        if frame >= active:
            return self.end_index
        return self.start_index + spread_index(frame, active, self.n_steps)

    @property
    def hold_frames(self):
        return int(round(self.final_hold * self.fps)) if self.model_time else 0

    @property
    def orbit_frames(self):
        if self.orbit_duration is None:
            return self.n_frames
        return max(1, min(self.n_frames, int(round(self.orbit_duration * self.fps))))

    @property
    def min_duration(self):
        """Shortest duration (s) that shows every selected saved step at this FPS."""
        return self.n_steps / self.fps

    def validate(self, n_saved=None):
        if self.view not in VIEWS:
            raise ExportError(f'view must be one of {VIEWS}')
        if self.fmt not in FORMATS:
            raise ExportError(f'format must be one of {FORMATS}')
        if self.fps not in FRAME_RATES:
            raise ExportError(f'frame rate must be one of {FRAME_RATES}')
        if (self.width, self.height) not in (*RESOLUTIONS.values(), *TEST_RESOLUTIONS.values()):
            raise ExportError('resolution must be 1280×720 or 1920×1080 (640×360 for quick tests)')
        if self.duration <= 0 or self.n_frames < 1:
            raise ExportError('duration must give at least one frame')
        if self.mode not in ('head', 'drawdown'):
            raise ExportError('mode must be head or drawdown')
        if n_saved is not None:
            for name in ('start_index', 'end_index'):
                if not 0 <= getattr(self, name) < n_saved:
                    raise ExportError(f'{name} outside the saved time axis')
        if self.model_time:
            if self.end_index < self.start_index:
                raise ExportError('model time range: end before start')
            if self.final_hold not in HOLDS:
                raise ExportError('final hold must be 0, 1 or 2 s')
            if self.hold_frames and self.n_frames >= self.n_steps and self.n_frames - self.hold_frames < self.n_steps:
                raise ExportError(
                    f'{self.n_frames} frames minus a {self.final_hold:g} s final hold ({self.hold_frames} frames) '
                    f'cannot show {self.n_steps} saved steps without skipping; shorten the hold or lengthen the video')
            if self.n_frames < self.n_steps:
                raise ExportError(
                    f'{self.n_frames} frames cannot show {self.n_steps} saved steps without skipping; '
                    f'increase the duration to at least {self.min_duration:g} s or raise the FPS')
        if self.particles:
            if self.reference_index is None:
                raise ExportError('Particles require an explicitly selected frozen reference flow field '
                                  '(reference TOTIM)')
            if self.particle_mode not in (ILLUSTRATIVE, TRAVEL_TIME):
                raise ExportError('particle mode must be illustrative or travel_time')
            if self.model_time and self.particle_mode == TRAVEL_TIME:
                raise ExportError('Model playback and "Estimated travel time — frozen flow field" cannot be '
                                  'combined: choose Illustrative particles or switch model time off')
            if not 1 <= self.particle_count <= 500:
                raise ExportError('particle count must be 1..500')
        if self.camera and self.orbit_duration is not None:
            if self.orbit_duration <= 0:
                raise ExportError('orbit duration must be positive')
            if self.orbit_duration > self.duration + 1e-9:
                raise ExportError(f'orbit duration {self.orbit_duration:g} s exceeds the video duration '
                                  f'{self.duration:g} s')
        if self.particle_style not in ('scientific', 'presentation'):
            raise ExportError('particle style must be scientific or presentation')
        if self.color_mode not in COLOR_MODES:
            raise ExportError('3D colour mode must be field or geometry')
        if self.max_pathlines is not None and self.max_pathlines < 1:
            raise ExportError('displayed pathlines must be ≥ 1')
        if not (self.model_time or self.camera or self.particles):
            raise ExportError('select at least one animated channel (model time, camera or particles)')
        return self

    def with_preset(self, name='presentation'):
        if name != 'presentation':
            return self
        p = PRESENTATION
        return replace(self, pathline_opacity=p['pathline_opacity'], pathline_width=p['pathline_width'],
                       particle_count=p['particle_count'], particle_size=p['particle_size'],
                       trail_seconds=p['trail_seconds'], block_opacity=p['block_opacity'], orbit_angle=p['orbit_angle'],
                       max_pathlines=p['max_pathlines'], particle_style='presentation', trail_opacity=0.9,
                       final_hold=(p['final_hold'] if self.model_time and
                                   self.n_frames - int(round(p['final_hold'] * self.fps)) >= self.n_steps else 0.0),
                       preset='presentation')

    def to_dict(self):
        d = asdict(self)
        d['n_frames'] = self.n_frames
        return d

    def to_json(self):
        return json.dumps(self.to_dict(), indent=1, default=str)

    @classmethod
    def from_dict(cls, d):
        d = dict(d); d.pop('n_frames', None)
        for k in ('clim', 'camera_start', 'particle_layers', 'display_layers', 'layer_visible', 'layer_opacity'):
            if d.get(k) is not None:
                d[k] = tuple(tuple(x) if isinstance(x, list) else x for x in d[k])
        return cls(**d)
