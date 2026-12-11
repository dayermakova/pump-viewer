"""Confirmed marker classification and conservative hydraulic-head safety screening."""

from dataclasses import dataclass
import numpy as np
from numpy.typing import NDArray


EXTREME_HEAD_LIMIT = 1e20  # invalid numerical magnitude, not an inferred dry marker


@dataclass(frozen=True)
class HeadValidity:
    inactive: NDArray
    dry: NDArray
    nonfinite: NDArray
    missing: NDArray
    warnings: tuple[str, ...] = ()

    @property
    def valid(self) -> NDArray:
        return ~(self.inactive | self.dry | self.nonfinite | self.missing)

    @classmethod
    def classify(
        cls, heads: NDArray, ibound: NDArray, *,
        hdry: float | None = None, hnoflo: float | None = None,
        missing: NDArray | None = None,
        screen_extreme_heads: bool = True,
    ) -> "HeadValidity":
        """Classify one frame; masked head entries are missing.

        A confirmed marker is matched against both its supplied numeric value and
        its float32 representation, using exact comparisons, never broad isclose.
        HNOFLO is classified as missing/no-flow rather than dry.
        Finite hydraulic heads with |h| >= 1e20 are excluded as missing
        unless already classified as confirmed dry. This is a safety screen,
        not an HDRY inference. Non-head quantities must opt out.
        """
        data = np.asanyarray(heads)
        bounds = np.asarray(ibound)
        if data.ndim != 3 or bounds.shape != data.shape:
            raise ValueError(f"heads/IBOUND shapes must match in 3D: {data.shape}, {bounds.shape}")
        if data.dtype.kind not in 'iuf':
            raise TypeError("heads must be numeric")
        absent = np.ma.getmaskarray(data).copy()
        if missing is not None:
            supplied = np.asarray(missing, dtype=bool)
            if supplied.shape != data.shape:
                raise ValueError("missing mask shape differs from frame")
            absent |= supplied
        raw = np.asarray(np.ma.getdata(data))
        nonfinite = ~np.isfinite(raw)
        warnings = []

        def marker_mask(marker: float | None, name: str) -> NDArray:
            if marker is None:
                warnings.append(f"{name} marker unknown; no marker inferred")
                return np.zeros(data.shape, dtype=bool)
            if not np.isfinite(marker):
                raise ValueError(f"{name} marker must be finite")
            with np.errstate(over='ignore'):
                single = float(np.float32(marker))
            return (raw == float(marker)) | (raw == single)

        dry = marker_mask(hdry, "HDRY")
        absent |= marker_mask(hnoflo, "HNOFLO")
        if screen_extreme_heads:
            # Float64 scalar comparisons preserve the physical threshold even
            # for Float32 binary output. No abs(integer) overflow or raw mutation.
            limit = np.float64(EXTREME_HEAD_LIMIT)
            extreme = ~nonfinite & ((raw >= limit) | (raw <= -limit)) & ~dry
            if np.any(extreme & ~absent):
                warnings.append('Extreme hydraulic heads (|h| >= 1e20) excluded as missing; dryness unconfirmed')
            absent |= extreme
        return cls(bounds == 0, dry, nonfinite, absent, tuple(warnings))
