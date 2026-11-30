"""Preserve raw signed IBOUND values (negative means constant head)."""

from dataclasses import dataclass
import numpy as np
from numpy.typing import NDArray
from .errors import DimensionMismatchError


@dataclass
class BoundaryConditions:
    ibound: NDArray

    def __post_init__(self) -> None:
        raw = np.asarray(self.ibound)
        if raw.dtype.kind not in "iu" or raw.dtype.kind == "b":
            raise DimensionMismatchError("ibound must be an integer array, not floats/bools")
        if raw.ndim != 3:
            raise DimensionMismatchError(f"ibound must have 3 dimensions, got {raw.shape}")
        self.ibound = raw.copy()

    @property
    def is_active(self) -> NDArray:
        return self.ibound > 0

    @property
    def is_inactive(self) -> NDArray:
        return self.ibound == 0

    @property
    def is_constant_head(self) -> NDArray:
        return self.ibound < 0
