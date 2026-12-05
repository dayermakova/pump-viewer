"""Statistics restricted to genuinely valid, unmasked drawdown values."""

from dataclasses import dataclass
import numpy as np


@dataclass(frozen=True)
class DrawdownStatistics:
    minimum: float | None
    maximum: float | None
    count: int


def summarize(frame: np.ma.MaskedArray) -> DrawdownStatistics:
    values = np.ma.asarray(frame, dtype=np.float64).compressed()
    if not values.size:
        return DrawdownStatistics(None, None, 0)
    if not np.all(np.isfinite(values)):
        raise ValueError("unmasked drawdown must be finite")
    return DrawdownStatistics(float(values.min()), float(values.max()), int(values.size))
