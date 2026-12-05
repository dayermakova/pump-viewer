"""Streaming global Δh limits for a fixed, unrounded colour scale."""

from dataclasses import dataclass
import numpy as np
from pump_viewer.core import ModelDataset
from .drawdown import BaselineMapping, DrawdownService


@dataclass(frozen=True)
class ScaleResult:
    minimum: float | None
    maximum: float | None
    valid_cell_count: int
    warnings: tuple[str, ...]
    scanned_frames: int
    skipped_frames: int

    @property
    def vmin(self) -> float | None:
        return self.minimum

    @property
    def vmax(self) -> float | None:
        return self.maximum


class ScaleScanner:
    def __init__(self, service: DrawdownService | None = None):
        self.service = service or DrawdownService()

    def scan(self, pumping: ModelDataset, baseline: ModelDataset,
             time_mapping: BaselineMapping, time_indices=None) -> ScaleResult:
        if not isinstance(time_mapping, BaselineMapping):
            raise ValueError("explicit BaselineMapping required")
        report = self.service.validate_pair(pumping, baseline)
        if not report.ok:
            raise ValueError("incompatible pair: " + '; '.join(report.violations))
        if time_indices is None:
            time_indices = range(len(pumping.heads.time_axis))
        indices = tuple(time_indices)
        # Mapping omissions are programmer errors, not 'incomplete frames'.
        for index in indices:
            time_mapping.baseline_index(index, pumping, baseline)
        warnings = list(report.warnings)
        low = high = None
        count = scanned = skipped = 0
        for index in indices:
            try:
                frame = self.service.calculate(pumping, baseline, time_mapping, index)
            except Exception as exc:
                # File readers can report a frame with missing layers as INCOMPLETE_FRAME.
                if 'INCOMPLETE_FRAME' not in str(exc).upper():
                    raise
                warnings.append(f"incomplete frame {index} skipped: {exc}")
                skipped += 1
                continue
            values = frame.compressed()
            scanned += 1
            if not values.size:
                warnings.append(f"frame {index}: empty valid mask")
                continue
            count += int(values.size)
            local_min = float(np.min(values))
            local_max = float(np.max(values))
            low = local_min if low is None else min(low, local_min)
            high = local_max if high is None else max(high, local_max)
        if count == 0:
            warnings.append("no valid drawdown values; fixed scale unavailable")
        elif low >= 0:
            warnings.append("all valid drawdown values are nonnegative")
        elif high <= 0:
            warnings.append("all valid drawdown values are nonpositive")
        return ScaleResult(low, high, count, tuple(warnings), scanned, skipped)
