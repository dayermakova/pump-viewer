"""Contracts for computed ground deformation (MODFLOW IBS / SUB / SWT output)."""
from __future__ import annotations
from dataclasses import dataclass, field

COMPACTION, SUBSIDENCE = 'compaction', 'subsidence'
COMPACTION_NOT_FOUND = 'Compaction results not found'
SUBSIDENCE_NOT_FOUND = 'Subsidence results not found'
SIM_UNAVAILABLE = 'Simulation results unavailable'
UNITS = ('m', 'mm')
SIGN_WARNING = ('sign convention and accumulation type (incremental / cumulative) not confirmed '
                'by the source; values are shown exactly as stored')

# Array TEXT labels written by MODFLOW subsidence packages (16 chars, right-justified).
# Only these are mapped to quantities; interbed-system arrays are listed, never mapped to layers.
LAYER_TEXTS = {'COMPACTION', 'LAYER COMPACTION'}
SURFACE_TEXTS = {'SUBSIDENCE'}
SYSTEM_TEXTS = {'SYSTM COMPACTION', 'NDSYS COMPACTION', 'DSYS COMPACTION', 'Z DISPLACEMENT',
                'CRITICAL HEAD', 'ND CRITICAL HEAD', 'D CRITICAL HEAD'}


class DeformationFileError(ValueError):
    """A deformation result file exists but is unreadable / incompatible."""


@dataclass(frozen=True)
class DeformationEntry:
    path: str
    size: int | None
    format: str
    purpose: str
    status: str


@dataclass
class DeformationResult:
    """One quantity from one file: own time axis, units (m in source), provenance."""
    kind: str                  # 'compaction' (nlay,nrow,ncol) | 'subsidence' (nrow,ncol)
    path: str
    text: str                  # array TEXT label in the file
    records: list              # [(kstp, kper, pertim, totim, {ilay: offset})]
    shape: tuple               # model grid (nlay, nrow, ncol)
    precision: str
    layers_present: tuple = ()  # 1-based model layers with records (compaction)
    source_units: str = 'm'    # model length unit; 'm' only when the project says metres
    warnings: tuple = (SIGN_WARNING,)
    metadata: dict = field(default_factory=dict)

    @property
    def id(self):
        return self.kind

    @property
    def name(self):
        import os
        return f'{self.kind.capitalize()} ({os.path.basename(self.path)}, "{self.text}")'


@dataclass
class DeformationInventory:
    directory: str
    entries: list
    compaction: DeformationResult | None
    subsidence: DeformationResult | None
    messages: list

    def message(self, kind):
        res = self.compaction if kind == COMPACTION else self.subsidence
        if res is not None:
            return f'{kind.capitalize()}: {len(res.records)} saved steps in {res.path}'
        return COMPACTION_NOT_FOUND if kind == COMPACTION else SUBSIDENCE_NOT_FOUND
