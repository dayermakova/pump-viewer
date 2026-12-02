"""Data model for MT3DMS transport results."""
from __future__ import annotations
from dataclasses import dataclass, field
from pathlib import Path
import numpy as np

MODEL_UNITS = 'model units'
RESULTS_NOT_FOUND = 'MT3DMS concentration results not found'


class TransportFileError(ValueError):
    """A transport file exists but cannot be read / does not match the model."""


@dataclass(frozen=True)
class InventoryEntry:
    path: str
    size: int | None          # None: referenced but missing
    format: str
    purpose: str
    status: str               # 'read', 'present (not decoded)', 'missing', 'error: …'


@dataclass
class IcbundMask:
    """Signed ICBUND: >0 active transport, 0 inactive, <0 constant concentration."""
    icbund: np.ndarray | None
    source: str                # file path, or 'unknown'
    status: str                # 'ok' | 'unknown' | 'shape mismatch …'

    @property
    def known(self):
        return self.icbund is not None and self.status == 'ok'

    def counts(self):
        if not self.known:
            return None
        a = self.icbund
        return dict(active=int((a > 0).sum()), inactive=int((a == 0).sum()), constant=int((a < 0).sum()))


@dataclass
class TransportComponent:
    """One species: its own UCN source, time axis, mask, units and provenance."""
    id: str                    # e.g. 'MT3D001' (file stem, never an invented name)
    name: str                  # label shown to the user: file name / header text
    path: str
    units: str = MODEL_UNITS
    species_index: int | None = None   # from MT3D###.UCN numbering when present
    header_text: str = ''
    mask: IcbundMask | None = None
    cinact: float | None = None        # inactive-concentration marker if known
    metadata: dict = field(default_factory=dict)

    def label(self):
        return self.name


@dataclass
class TransportInventory:
    directory: str
    entries: list[InventoryEntry]
    components: list[TransportComponent]
    mask: IcbundMask
    messages: list[str]

    @property
    def found(self):
        return bool(self.components)

    def summary(self):
        if not self.found:
            return RESULTS_NOT_FOUND
        kind = 'MF6 GWT' if self.components[0].metadata.get('format') == 'mf6-gwt' else 'MT3DMS'
        return f'{len(self.components)} {kind} component(s): ' + ', '.join(c.id for c in self.components)
