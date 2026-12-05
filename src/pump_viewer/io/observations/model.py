"""Observation data contract (Stage 2).

Indices are 0-based internally (``layer``, ``row``, ``column``); the user
interface and CLI show them 1-based. Missing values stay NaN, never 0.
"""
from __future__ import annotations
from dataclasses import dataclass, field
import numpy as np

OBSERVATION_KINDS = ('head', 'drawdown', 'concentration', 'compaction', 'subsidence')
UNITS = {'head': 'm', 'drawdown': 'm', 'concentration': 'unknown', 'compaction': 'm', 'subsidence': 'm'}


class ObservationFormatError(ValueError):
    """The file is not a recognised observation file; nothing was guessed."""


@dataclass(frozen=True)
class ObservationPoint:
    id: str
    name: str
    kind: str
    layer: int | None          # 0-based; None if the source has none (e.g. surface subsidence)
    row: int | None            # 0-based, row 0 = north
    column: int | None         # 0-based, column 0 = west
    x: float                   # Pump Viewer local metres (SW corner origin)
    y: float
    z: float | None = None
    times: np.ndarray = field(default_factory=lambda: np.empty(0))
    observed: np.ndarray = field(default_factory=lambda: np.empty(0))
    simulated: np.ndarray | None = None
    units: str = 'm'
    source: str = ''
    metadata: dict = field(default_factory=dict)

    @property
    def inside(self) -> bool:
        return self.row is not None and self.column is not None

    @property
    def has_observed(self) -> bool:
        return bool(np.isfinite(np.asarray(self.observed, dtype=float)).any())

    def label(self) -> str:
        lay = f'L{self.layer + 1}' if self.layer is not None else 'surface'
        cell = f'R{self.row + 1} C{self.column + 1}' if self.inside else 'outside grid'
        return f'{self.name} | {self.kind} | {lay} | {cell}'


@dataclass(frozen=True)
class ObservationFile:
    """Inventory of one observation file (status: ok / empty / missing)."""
    kind: str
    path: str | None
    status: str
    points: tuple = ()
    size_bytes: int = 0
    record_slots: int = 0
    warnings: tuple = ()
    metadata: dict = field(default_factory=dict)

    @property
    def n_points(self) -> int:
        return len(self.points)

    @property
    def n_observed_values(self) -> int:
        return int(sum(np.isfinite(np.asarray(p.observed, dtype=float)).sum() for p in self.points))
