"""Cell-exact vertical sections in local model coordinates (no resampling of heads)."""
from __future__ import annotations
from dataclasses import dataclass
import math
import numpy as np
from .drawdown import DrawdownService
from .masks import HeadValidity
from .section_quality import quality_masks
from .section_features import SectionFeatures, load_features


@dataclass(frozen=True)
class SectionLine:
    kind: str
    index: int | None = None
    start: tuple[float, float] | None = None
    end: tuple[float, float] | None = None

    @classmethod
    def row(cls, index):
        return cls('row', index)

    @classmethod
    def column(cls, index):
        return cls('column', index)

    @classmethod
    def segment(cls, start, end):
        return cls('segment', start=tuple(start), end=tuple(end))

    def endpoints(self, dataset):
        g, tr = dataset.grid, dataset.transform
        w, h = float(g.delr.sum()), float(g.delc.sum())
        if self.kind == 'row':
            if not isinstance(self.index, (int, np.integer)) or not 0 <= self.index < g.nrow:
                raise ValueError('Row outside grid')
            _, y = tr.cell_center(int(self.index), 0)
            return (0., y), (w, y)
        if self.kind == 'column':
            if not isinstance(self.index, (int, np.integer)) or not 0 <= self.index < g.ncol:
                raise ValueError('Column outside grid')
            x, _ = tr.cell_center(0, int(self.index))
            return (x, h), (x, 0.)
        if self.kind != 'segment':
            raise ValueError('Unknown section type')
        return self.start, self.end

    def description(self):
        if self.kind == 'row':
            return f'Row {self.index + 1} (west → east)'
        if self.kind == 'column':
            return f'Column {self.index + 1} (north → south)'
        return 'Two-point segment'


@dataclass(frozen=True)
class SectionGeometry:
    line: SectionLine
    start: tuple[float, float]
    end: tuple[float, float]
    clipped_start: tuple[float, float]
    clipped_end: tuple[float, float]
    rows: np.ndarray
    columns: np.ndarray
    edges: np.ndarray  # cumulative distance from requested start, n+1
    top: np.ndarray  # (nlay, n crossed cells), absolute physical elevations
    bottom: np.ndarray
    warnings: tuple[str, ...]
    features: SectionFeatures = SectionFeatures()

    @property
    def distance(self):
        return (self.edges[:-1] + self.edges[1:]) / 2

    def locate(self, distance, elevation):
        """Return (layer, sample index) or None; shared boundaries prefer upper layer."""
        if not (self.edges[0] <= distance <= self.edges[-1]):
            return None
        n = min(len(self.rows)-1, int(np.searchsorted(self.edges, distance, side='right')-1))
        for k in range(self.top.shape[0]):
            if self.bottom[k,n] < self.top[k,n] and self.bottom[k,n] <= elevation <= self.top[k,n]:
                return k, n
        return None


@dataclass(frozen=True)
class SectionProfile:
    geometry: SectionGeometry
    time_index: int
    totim: float
    heads: np.ndarray  # invalid entries are NaN, never numerical sentinels
    valid: np.ndarray
    dry: np.ndarray
    inactive: np.ndarray
    drawdown: np.ndarray | None
    drawdown_valid: np.ndarray | None
    raw_heads: np.ndarray
    raw_valid: np.ndarray
    suspect: np.ndarray
    raw_drawdown: np.ndarray | None
    baseline_suspect: np.ndarray | None
    baseline_heads: np.ndarray | None
    markers: tuple[dict, ...] = ()


class SectionService:
    @staticmethod
    def geometry(dataset, line: SectionLine) -> SectionGeometry:
        g, tr = dataset.grid, dataset.transform
        g.validate()
        a, b = (np.asarray(p, dtype=float) for p in line.endpoints(dataset))
        if a.shape != (2,) or b.shape != (2,) or not np.isfinite([a,b]).all():
            raise ValueError('Section points must be finite X, Y pairs')
        d = b-a
        length = math.hypot(*d)
        if not math.isfinite(length) or length == 0:
            raise ValueError('Section points must differ')
        xe = np.r_[0., np.cumsum(g.delr if tr.col_zero_west else g.delr[::-1])]
        ye = np.r_[0., np.cumsum(g.delc[::-1] if tr.row_zero_north else g.delc)]
        lo, hi = 0., 1.
        # Slab clip against the full rectangular model in local coordinates.
        for p, v, upper in zip(a, d, (xe[-1], ye[-1])):
            if v == 0:
                if not 0 <= p <= upper:
                    raise ValueError('Line does not intersect model')
            else:
                t0, t1 = sorted((-p/v, (upper-p)/v))
                lo, hi = max(lo, t0), min(hi, t1)
        if hi <= lo:
            raise ValueError('Line does not intersect model over a nonzero length')
        # Split at every grid edge. A corner touch has no length and is not sampled.
        cuts = [lo, hi]
        for p, v, edges in zip(a, d, (xe, ye)):
            if v:
                cuts.extend(t for t in (edges[1:-1]-p)/v if lo < t < hi)
        ordered = sorted(cuts)
        unique = [ordered[0]]
        for t in ordered[1:-1]:
            if t - unique[-1] > 8*np.finfo(float).eps and hi-t > 8*np.finfo(float).eps:
                unique.append(t)
        unique.append(hi)
        ts = np.asarray(unique)
        xy = a + ((ts[1:] + ts[:-1])/2)[:,None]*d
        # Along an internal edge select east/north side; outer edges select interior.
        cols = np.clip(np.searchsorted(xe, xy[:,0], side='right')-1, 0, g.ncol-1)
        rows = np.clip(np.searchsorted(ye, xy[:,1], side='right')-1, 0, g.nrow-1)
        if not tr.col_zero_west:
            cols = g.ncol-1-cols
        if tr.row_zero_north:
            rows = g.nrow-1-rows
        top = np.stack([g.layer_top(k)[rows,cols] for k in range(g.nlay)])
        bottom = np.stack([g.layer_bottom(k)[rows,cols] for k in range(g.nlay)])
        warnings = ('Line clipped to model boundary',) if lo > 0 or hi < 1 else ()
        return SectionGeometry(line, tuple(a), tuple(b), tuple(a+lo*d), tuple(a+hi*d),
                               rows, cols, ts*length, top, bottom, warnings, load_features(dataset))

    @staticmethod
    def from_frame(dataset, geometry, time_index, heads, drawdown=None):
        tp = dataset.heads.time_axis.by_index(time_index)
        if np.shape(heads) != dataset.grid.shape:
            raise ValueError('Incomplete head frame')
        masks = HeadValidity.classify(heads, dataset.boundaries.ibound,
                                     hdry=dataset.metadata.hdry, hnoflo=dataset.metadata.hnoflo,
                                     screen_extreme_heads=(getattr(dataset.metadata, 'quantity', None) or 'head') == 'head')
        ix = (slice(None), geometry.rows, geometry.columns)
        raw_valid = masks.valid[ix]
        raw_heads = np.asarray(np.ma.getdata(heads), dtype=float)[ix]
        raw_dd = None
        if drawdown is not None:
            if np.shape(drawdown) != dataset.grid.shape:
                raise ValueError('Incomplete drawdown frame')
            raw_dd = np.ma.asarray(drawdown)[ix]
        suspect, base_suspect, base_heads = quality_masks(dataset, raw_heads, raw_dd, geometry.bottom, raw_valid)
        zero = None
        if getattr(dataset.metadata, 'quantity', None) == 'porosity':
            from pump_viewer.qc import field_validity
            q = field_validity(dataset, heads)
            raw_valid = q.valid[ix]
            suspect = suspect | q.suspect[ix]
            zero = q.zero[ix]
        valid = raw_valid & ~suspect
        values = np.where(valid, raw_heads, np.nan)
        dd = dd_valid = raw_dd_values = None
        if raw_dd is not None:
            raw = np.asarray(np.ma.getdata(raw_dd), dtype=float)
            joint = raw_valid & ~np.ma.getmaskarray(raw_dd) & np.isfinite(raw)
            raw_dd_values = np.where(joint, raw, np.nan)
            dd_valid = joint & ~suspect & ~base_suspect
            dd = np.where(dd_valid, raw, np.nan)
        profile = SectionProfile(geometry, time_index, tp.totim, values, valid,
                                 masks.dry[ix], masks.inactive[ix], dd, dd_valid,
                                 raw_heads, raw_valid, suspect, raw_dd_values, base_suspect, base_heads,
                                 geometry.features.markers(geometry,tp.kper))
        if zero is not None:
            object.__setattr__(profile, 'zero', zero)
        if getattr(dataset.metadata, 'quantity', None) == 'concentration':
            object.__setattr__(profile, 'constant', np.asarray(dataset.boundaries.ibound)[ix] < 0)   # VIS-11
        return profile

    def calculate(self, dataset, line, time_index, baseline=None, mapping=None):
        dataset.heads.time_axis.by_index(time_index)
        if (baseline is None) != (mapping is None):
            raise ValueError('Drawdown requires explicit baseline and time mapping')
        geometry = self.geometry(dataset, line)
        heads = dataset.get_heads(time_index)
        dd = DrawdownService().calculate(dataset, baseline, mapping, time_index) if baseline is not None else None
        return self.from_frame(dataset, geometry, time_index, heads, dd)
