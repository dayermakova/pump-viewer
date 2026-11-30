"""Saved MODFLOW output states, not a resampling or pairing algorithm."""

from dataclasses import dataclass
from enum import Enum
import math
from .errors import IncompleteDatasetError


class TimeUnit(str, Enum):
    UNKNOWN = "unknown"
    SECONDS = "seconds"
    MINUTES = "minutes"
    HOURS = "hours"
    DAYS = "days"
    YEARS = "years"


@dataclass(frozen=True)
class TimePoint:
    kstp: int
    kper: int
    pertim: float
    totim: float
    sequence_id: int


@dataclass
class TimeAxis:
    points: tuple[TimePoint, ...]
    unit: TimeUnit = TimeUnit.UNKNOWN

    def __post_init__(self) -> None:
        self.points = tuple(self.points)
        self.validate()

    def validate(self) -> None:
        if not isinstance(self.unit, TimeUnit):
            raise IncompleteDatasetError(f"invalid TimeUnit: {self.unit!r}")
        if not self.points:
            raise IncompleteDatasetError("time axis has no output points")
        identifiers: set[int] = set()
        previous_kper = -1
        for index, point in enumerate(self.points):
            if not isinstance(point, TimePoint):
                raise IncompleteDatasetError(f"time axis point {index} is not a TimePoint")
            for name in ("kstp", "kper", "sequence_id"):
                val = getattr(point, name)
                if isinstance(val, bool) or not isinstance(val, int) or val < 0:
                    raise IncompleteDatasetError(f"time point {index}: {name} must be a nonnegative integer")
            if point.sequence_id in identifiers:
                raise IncompleteDatasetError(f"duplicate sequence_id {point.sequence_id}")
            identifiers.add(point.sequence_id)
            if not math.isfinite(point.totim) or not math.isfinite(point.pertim):
                raise IncompleteDatasetError(f"time point {index}: TOTIM/PERTIM must be finite")
            if point.pertim < 0 or point.totim < 0:
                raise IncompleteDatasetError(f"time point {index}: TOTIM/PERTIM cannot be negative")
            if point.kper < previous_kper:
                raise IncompleteDatasetError(f"time point {index}: KPER decreases")
            previous_kper = point.kper

    def __len__(self) -> int:
        return len(self.points)

    def by_index(self, index: int) -> TimePoint:
        if isinstance(index, bool) or not isinstance(index, int) or not 0 <= index < len(self.points):
            raise IndexError(f"time index {index!r} outside [0, {len(self.points)})")
        return self.points[index]

    def find_totim(self, t: float) -> list[TimePoint]:
        if not math.isfinite(t):
            raise ValueError("TOTIM query must be finite")
        return [point for point in self.points if point.totim == t]

    def nearest_totim(self, t: float) -> TimePoint:
        """Navigation only; do not use for automatic baseline matching."""
        if not math.isfinite(t):
            raise ValueError("TOTIM query must be finite")
        low = min(p.totim for p in self.points)
        high = max(p.totim for p in self.points)
        if not low <= t <= high:
            raise IndexError(f"TOTIM {t} outside [{low}, {high}]")
        return min(self.points, key=lambda p: abs(p.totim - t))
