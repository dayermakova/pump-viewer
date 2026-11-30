"""Planar coordinates. Corners always SW, SE, NE, NW (model coordinates).

Cell coordinates use a southwestern origin and north-first MODFLOW row order;
rotation and translation apply only in model_to_world/world_to_model.
"""

from dataclasses import dataclass
import math
from .grid import StructuredGrid
from .errors import GeometryError


@dataclass
class GridTransform:
    grid: StructuredGrid
    x_origin: float = 0.0
    y_origin: float = 0.0
    rotation_deg: float = 0.0
    crs: str | None = None
    row_zero_north: bool = True
    col_zero_west: bool = True

    def validate(self) -> None:
        for name in ("x_origin", "y_origin", "rotation_deg"):
            if not math.isfinite(getattr(self, name)):
                raise GeometryError(f"transform.{name} must be finite")
        if not isinstance(self.row_zero_north, bool) or not isinstance(self.col_zero_west, bool):
            raise GeometryError("transform orientation flags must be boolean")
        if self.crs is not None and not isinstance(self.crs, str):
            raise GeometryError("transform.crs must be a string or None")

    def _edges(self, row: int, col: int) -> tuple[float, float, float, float]:
        if not isinstance(row, (int,)) or not isinstance(col, (int,)):
            raise IndexError("row and col must be integer indices")
        if not 0 <= row < self.grid.nrow or not 0 <= col < self.grid.ncol:
            raise IndexError(f"cell row={row}, col={col} outside grid {self.grid.shape}")
        self.grid.validate()
        x0 = float(self.grid.delr[:col].sum())
        x1 = x0 + float(self.grid.delr[col])
        y0 = float(self.grid.delc[:row].sum())
        y1 = y0 + float(self.grid.delc[row])
        if not self.col_zero_west:
            total = float(self.grid.delr.sum())
            x0, x1 = total - x1, total - x0
        if self.row_zero_north:
            total = float(self.grid.delc.sum())
            y0, y1 = total - y1, total - y0
        return x0, x1, y0, y1

    def cell_center(self, row: int, col: int) -> tuple[float, float]:
        """Local model coordinates, without origin offset or rotation."""
        x0, x1, y0, y1 = self._edges(row, col)
        return (x0 + x1) / 2, (y0 + y1) / 2

    def cell_corners(self, row: int, col: int) -> tuple[tuple[float, float], ...]:
        """Local corners ordered southwest, southeast, northeast, northwest."""
        x0, x1, y0, y1 = self._edges(row, col)
        return ((x0, y0), (x1, y0), (x1, y1), (x0, y1))

    def model_to_world(self, x: float, y: float) -> tuple[float, float]:
        self.validate()
        theta = math.radians(self.rotation_deg)
        c, s = math.cos(theta), math.sin(theta)
        return (self.x_origin + c*x - s*y, self.y_origin + s*x + c*y)

    def world_to_model(self, x: float, y: float) -> tuple[float, float]:
        self.validate()
        theta = math.radians(self.rotation_deg)
        c, s = math.cos(theta), math.sin(theta)
        dx, dy = x - self.x_origin, y - self.y_origin
        return (c*dx + s*dy, -s*dx + c*dy)
