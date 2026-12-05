"""Composition and dimensional validation; no drawdown or validity masks."""

from dataclasses import dataclass
from numpy.typing import NDArray
from .grid import StructuredGrid
from .coordinates import GridTransform
from .boundaries import BoundaryConditions
from .heads import HeadDataSource
from .metadata import ModelMetadata
from .errors import DimensionMismatchError, IncompleteDatasetError
from .validation import check_source, check_units


@dataclass
class ModelDataset:
    grid: StructuredGrid
    transform: GridTransform
    boundaries: BoundaryConditions
    heads: HeadDataSource
    metadata: ModelMetadata
    baseline: HeadDataSource | None = None

    def validate(self) -> None:
        for name in ("grid", "transform", "boundaries", "heads", "metadata"):
            if getattr(self, name) is None:
                raise IncompleteDatasetError(f"dataset.{name} is missing")
        self.grid.validate()
        self.transform.validate()
        if self.transform.grid is not self.grid:
            raise DimensionMismatchError("transform.grid must reference dataset.grid")
        if self.boundaries.ibound.shape != self.grid.shape:
            raise DimensionMismatchError(
                f"IBOUND: expected {self.grid.shape}, got {self.boundaries.ibound.shape}")
        if not isinstance(self.metadata.name, str) or not self.metadata.name.strip():
            raise IncompleteDatasetError("metadata.name must be nonempty")
        if not isinstance(self.metadata.source_format, str) or not self.metadata.source_format.strip():
            raise IncompleteDatasetError("metadata.source_format must be nonempty")
        check_source(self.heads, self.grid.shape, "heads")
        check_units(self.metadata.time_unit, self.heads.time_axis.unit, "heads")
        if self.baseline is not None:
            check_source(self.baseline, self.grid.shape, "baseline")
            check_units(self.metadata.time_unit, self.baseline.time_axis.unit, "baseline")

    def get_heads(self, time_index: int) -> NDArray:
        return self.heads.read_frame(time_index)

    def get_layer_heads(self, time_index: int, layer: int) -> NDArray:
        return self.heads.read_layer(time_index, layer)

    def close(self) -> None:
        try:
            self.heads.close()
        finally:
            if self.baseline is not None and self.baseline is not self.heads:
                self.baseline.close()
