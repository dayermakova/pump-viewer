"""Provenance and confirmed numerical markers; None means unknown."""

from dataclasses import dataclass
from numpy.typing import NDArray
from .time_axis import TimeUnit


@dataclass
class ModelMetadata:
    name: str
    source_format: str
    length_unit: str | None
    time_unit: TimeUnit
    source_files: tuple[str, ...] = ()
    source_hashes: dict[str, str] | None = None
    warnings: tuple[str, ...] = ()
    geometry_provenance: dict[str, str] | None = None
    adapter_version: str | None = None
    hdry: float | None = None
    hnoflo: float | None = None

    budget_periods: tuple[tuple[float, int, float], ...] | None = None
    budget_units: tuple[int, ...] | None = None

    effective_porosity: NDArray | None = None
    porosity_source: str | None = None
    starting_heads: NDArray | None = None
    steady_periods: tuple[int, ...] = ()
    # MF6 DIS raw domain; BoundaryConditions retains the legacy active mask.
    idomain: NDArray | None = None
    vtk_source_identity: dict | None = None
    vtk_dependencies_complete: bool = False

    def __post_init__(self) -> None:
        self.source_files = tuple(self.source_files)
        self.warnings = tuple(self.warnings)
        if self.source_hashes is None:
            self.source_hashes = {}
        if self.geometry_provenance is None:
            self.geometry_provenance = {}
