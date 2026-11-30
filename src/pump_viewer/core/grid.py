"""Physical MODFLOW grid; row order is never reversed here."""

from dataclasses import dataclass
import numpy as np
from numpy.typing import NDArray
from .errors import DimensionMismatchError, GeometryError


@dataclass
class StructuredGrid:
    nlay: int
    nrow: int
    ncol: int
    delr: NDArray
    delc: NDArray
    top: NDArray
    botm: NDArray
    laycbd: NDArray | None = None

    def __post_init__(self) -> None:
        self.delr = np.asarray(self.delr, dtype=np.float64)
        self.delc = np.asarray(self.delc, dtype=np.float64)
        self.top = np.asarray(self.top, dtype=np.float64)
        self.botm = np.asarray(self.botm, dtype=np.float64)
        if self.laycbd is not None:
            self.laycbd = np.asarray(self.laycbd)

    @property
    def shape(self) -> tuple[int, int, int]:
        return self.nlay, self.nrow, self.ncol

    @property
    def cell_count(self) -> int:
        return self.nlay * self.nrow * self.ncol

    def _check_layer(self, k: int) -> None:
        if not isinstance(k, (int, np.integer)) or not 0 <= k < self.nlay:
            raise IndexError(f"layer {k!r} outside [0, {self.nlay})")

    def layer_top(self, k: int) -> NDArray:
        self._check_layer(k)
        return self.top if k == 0 else self.botm[k - 1]

    def layer_bottom(self, k: int) -> NDArray:
        self._check_layer(k)
        return self.botm[k]

    def cell_thickness(self, k: int, i: int, j: int) -> float:
        self._check_layer(k)
        if not 0 <= i < self.nrow or not 0 <= j < self.ncol:
            raise IndexError(f"cell ({k}, {i}, {j}) outside {self.shape}")
        return float(self.layer_top(k)[i, j] - self.botm[k, i, j])

    def validate(self) -> None:
        for name in ("nlay", "nrow", "ncol"):
            value = getattr(self, name)
            if isinstance(value, (bool, np.bool_)) or not isinstance(value, (int, np.integer)) or value <= 0:
                raise GeometryError(f"{name} must be a positive integer, got {value!r}")
        expected = {"delr": (self.ncol,), "delc": (self.nrow,),
                    "top": (self.nrow, self.ncol), "botm": self.shape}
        for name, shape in expected.items():
            array = getattr(self, name)
            if array.shape != shape:
                raise DimensionMismatchError(f"grid.{name}: expected {shape}, got {array.shape}")
            if not np.all(np.isfinite(array)):
                raise GeometryError(f"grid.{name} contains non-finite values")
        for name in ("delr", "delc"):
            array = getattr(self, name)
            if np.any(array <= 0):
                raise GeometryError(f"grid.{name} must be strictly positive")
        if self.laycbd is not None:
            if self.laycbd.shape != (self.nlay,):
                raise DimensionMismatchError(f"grid.laycbd: expected {(self.nlay,)}, got {self.laycbd.shape}")
            if np.any(self.laycbd != 0):
                raise GeometryError("LAYCBD != 0: quasi-3D confining beds are unsupported")
        invalid = np.argwhere(self.top <= self.botm[0])
        if invalid.size:
            i, j = map(int, invalid[0])
            raise GeometryError(f"layer 0 thickness must be positive at row={i}, col={j}")
        for k in range(1, self.nlay):
            invalid = np.argwhere(self.botm[k - 1] < self.botm[k])
            if invalid.size:
                i, j = map(int, invalid[0])
                raise GeometryError(f"bottom elevations increase downward at layer={k}, row={i}, col={j}")
