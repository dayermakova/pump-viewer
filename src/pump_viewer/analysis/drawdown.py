"""Explicit baseline pairing and physically unmodified drawdown in metres.

The caller is responsible for baseline provenance: STRT is NOT a natural
baseline merely because it has compatible geometry. Set metadata provenance
(e.g. geometry_provenance['head_scenario']='strt-not-baseline') to reject it.
Validation never infers the origin of an unlabelled array from its values.
"""

from dataclasses import dataclass, field
from collections.abc import Mapping
import numpy as np
from pump_viewer.core import ModelDataset
from .masks import HeadValidity


@dataclass(frozen=True)
class BaselineMapping:
    """Either exact pumping-index -> baseline-index entries OR explicit steady frame."""
    indices: Mapping[int, int] = field(default_factory=dict)
    steady_baseline_index: int | None = None

    def __post_init__(self) -> None:
        entries = dict(self.indices)
        if self.steady_baseline_index is not None and entries:
            raise ValueError("choose explicit indices OR a steady baseline")
        if self.steady_baseline_index is None and not entries:
            raise ValueError("baseline mapping must be explicit")
        for a, b in entries.items():
            self._nonnegative(a)
            self._nonnegative(b)
        if self.steady_baseline_index is not None:
            self._nonnegative(self.steady_baseline_index)
        object.__setattr__(self, 'indices', entries)

    @staticmethod
    def _nonnegative(index: int) -> None:
        if isinstance(index, (bool, np.bool_)) or not isinstance(index, (int, np.integer)) or index < 0:
            raise ValueError("time mapping indices must be nonnegative integers")

    def baseline_index(self, pumping_index: int, pumping: ModelDataset, baseline: ModelDataset) -> int:
        pumping.heads.time_axis.by_index(pumping_index)
        if self.steady_baseline_index is not None:
            target = self.steady_baseline_index
        else:
            if pumping_index not in self.indices:
                raise ValueError(f"no explicit baseline mapping for pumping frame {pumping_index}")
            target = self.indices[pumping_index]
        baseline.heads.time_axis.by_index(target)
        return target


@dataclass(frozen=True)
class ValidationReport:
    ok: bool
    violations: tuple[str, ...]
    warnings: tuple[str, ...]

    @property
    def success(self) -> bool:
        return self.ok


def _provenance(dataset: ModelDataset) -> str:
    metadata = dataset.metadata
    fragments = [str(metadata.source_format), *metadata.warnings]
    fragments.extend(f"{key}={value}" for key, value in metadata.geometry_provenance.items())
    return ' '.join(fragments).lower()


class DrawdownService:
    """No VE, clipping, time guessing, regridding or automatic STRT detection."""

    def __init__(self, *, atol: float = 1e-8, rtol: float = 1e-10,
                 plausibility_check: bool = False):
        if atol < 0 or rtol < 0:
            raise ValueError("geometry tolerances cannot be negative")
        self.atol, self.rtol = atol, rtol
        self.plausibility_check = plausibility_check

    def validate_pair(self, pumping: ModelDataset, baseline: ModelDataset) -> ValidationReport:
        violations: list[str] = []
        warnings: list[str] = []
        for label, ds in (("pumping", pumping), ("baseline", baseline)):
            try:
                ds.grid.validate()
                ds.transform.validate()
                if ds.transform.grid is not ds.grid:
                    raise ValueError("transform.grid is not dataset.grid")
                if ds.boundaries.ibound.shape != ds.grid.shape:
                    raise ValueError("IBOUND shape mismatch")
            except (ValueError, TypeError, AttributeError) as exc:
                violations.append(f"{label} geometry invalid: {exc}")
        if violations:
            return ValidationReport(False, tuple(violations), tuple(warnings))
        if pumping.grid.shape != baseline.grid.shape:
            violations.append(f"grid dimensions differ: {pumping.grid.shape} vs {baseline.grid.shape}")
        else:
            for name in ("delr", "delc", "top", "botm"):
                left, right = getattr(pumping.grid, name), getattr(baseline.grid, name)
                if not np.allclose(left, right, rtol=self.rtol, atol=self.atol):
                    violations.append(f"grid.{name} differs")
            if not np.array_equal(pumping.boundaries.ibound, baseline.boundaries.ibound):
                violations.append("IBOUND differs between scenarios")
        for name in ("x_origin", "y_origin", "rotation_deg"):
            a, b = getattr(pumping.transform, name), getattr(baseline.transform, name)
            if not np.isclose(a, b, atol=self.atol, rtol=self.rtol):
                violations.append(f"transform.{name} differs")
        for name in ("crs", "row_zero_north", "col_zero_west"):
            if getattr(pumping.transform, name) != getattr(baseline.transform, name):
                violations.append(f"transform.{name} differs")
        for name in ("length_unit", "time_unit"):
            a, b = getattr(pumping.metadata, name), getattr(baseline.metadata, name)
            if a is None or b is None or str(a).lower().startswith('unknown') or str(b).lower().startswith('unknown'):
                violations.append(f"{name} unknown: cannot certify metre/time compatibility")
            elif a != b:
                violations.append(f"{name} differs: {a} vs {b}")
        for label, ds in (("pumping", pumping), ("baseline", baseline)):
            if ds.heads.time_axis.unit != ds.metadata.time_unit:
                violations.append(f"{label} source time unit disagrees with metadata")
            if ds.metadata.hdry is None:
                warnings.append(f"{label}: HDRY marker unknown")
            if ds.metadata.hnoflo is None:
                warnings.append(f"{label}: HNOFLO marker unknown")
        provenance = _provenance(baseline)
        if any(tag in provenance for tag in ('strt-not-baseline', 'initial-only', 'not-a-baseline')):
            violations.append("baseline provenance explicitly disallows STRT/initial heads")
        elif self.plausibility_check and ('strt' in provenance or 'initial' in provenance):
            violations.append("baseline identified as starting heads, not a validated natural baseline")
        if self.plausibility_check and not violations and pumping.grid.shape == baseline.grid.shape:
            try:
                a = np.asarray(pumping.get_heads(0), dtype=float)
                b = np.asarray(baseline.get_heads(0), dtype=float)
                if a.shape != pumping.grid.shape or b.shape != baseline.grid.shape:
                    violations.append("head frame shape differs from grid")
                else:
                    mask = (HeadValidity.classify(a, pumping.boundaries.ibound,
                             hdry=pumping.metadata.hdry, hnoflo=pumping.metadata.hnoflo).valid &
                            HeadValidity.classify(b, baseline.boundaries.ibound,
                             hdry=baseline.metadata.hdry, hnoflo=baseline.metadata.hnoflo).valid)
                    if not mask.any():
                        violations.append("no jointly valid heads in checked frames")
                    elif np.all(b[mask] == 0) and np.any(np.abs(a[mask]) > 1):
                        violations.append("implausible all-zero baseline against nonzero pumping heads")
            except Exception as exc:
                violations.append(f"cannot inspect heads: {exc}")
        elif not violations:
            # A lightweight existence check, without materializing the whole series.
            try:
                a = pumping.get_heads(0)
                b = baseline.get_heads(0)
                if np.shape(a) != pumping.grid.shape or np.shape(b) != baseline.grid.shape:
                    violations.append("head frame shape differs from grid")
                else:
                    av = HeadValidity.classify(a, pumping.boundaries.ibound,
                        hdry=pumping.metadata.hdry, hnoflo=pumping.metadata.hnoflo).valid
                    bv = HeadValidity.classify(b, baseline.boundaries.ibound,
                        hdry=baseline.metadata.hdry, hnoflo=baseline.metadata.hnoflo).valid
                    if not (av & bv).any():
                        if len(pumping.heads.time_axis) == 1 and len(baseline.heads.time_axis) == 1:
                            violations.append("no jointly valid heads in the only available frames")
                        else:
                            warnings.append("first frames contain no jointly valid heads; check mapped frames")
            except Exception as exc:
                from .work import Cancelled
                if isinstance(exc, Cancelled):
                    raise
                warnings.append(f"first-frame validity unavailable: {exc}")
        return ValidationReport(not violations, tuple(violations), tuple(warnings))

    def calculate(self, pumping: ModelDataset, baseline: ModelDataset,
                  time_mapping: BaselineMapping, time_index: int) -> np.ma.MaskedArray:
        if not isinstance(time_mapping, BaselineMapping):
            raise ValueError("explicit BaselineMapping required")
        report = self.validate_pair(pumping, baseline)
        if not report.ok:
            raise ValueError("incompatible pumping/baseline pair: " + '; '.join(report.violations))
        baseline_index = time_mapping.baseline_index(time_index, pumping, baseline)
        pump = pumping.get_heads(time_index)
        base = baseline.get_heads(baseline_index)
        return drawdown_from_frames(pumping, baseline, pump, base)


def drawdown_from_frames(pumping: ModelDataset, baseline: ModelDataset,
                         pump, base) -> np.ma.MaskedArray:
    """Shared calculation for a previously validated model/reference pair.

    Exporters may validate once and reuse a fixed, immutable reference frame.
    DrawdownService.calculate retains its existing pairing checks.
    """
    if np.shape(pump) != pumping.grid.shape or np.shape(base) != baseline.grid.shape:
        raise ValueError("incomplete/incorrect head frame dimensions")
    pump_mask = HeadValidity.classify(pump, pumping.boundaries.ibound,
                        hdry=pumping.metadata.hdry, hnoflo=pumping.metadata.hnoflo).valid
    base_mask = HeadValidity.classify(base, baseline.boundaries.ibound,
                        hdry=baseline.metadata.hdry, hnoflo=baseline.metadata.hnoflo).valid
    values = np.asarray(np.ma.getdata(base), dtype=np.float64) - np.asarray(
        np.ma.getdata(pump), dtype=np.float64)
    return np.ma.array(values, mask=~(pump_mask & base_mask), copy=False)


def validate_pair(pumping: ModelDataset, baseline: ModelDataset) -> ValidationReport:
    return DrawdownService().validate_pair(pumping, baseline)
