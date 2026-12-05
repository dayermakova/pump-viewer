"""MT3DMS transport results (UCN concentrations, BTN ICBUND) — read-only, UI-free.

Nothing here runs MT3DMS or invents data: if no UCN file exists the inventory
says so and no concentration source is created.
"""
from .model import (TransportComponent, TransportInventory, InventoryEntry, IcbundMask,
                    TransportFileError, MODEL_UNITS, RESULTS_NOT_FOUND)
from .ucn import UcnComponentSource, open_component
from .btn import read_icbund
from .discover import discover_transport, component_dataset

__all__ = ['TransportComponent', 'TransportInventory', 'InventoryEntry', 'IcbundMask',
           'TransportFileError', 'MODEL_UNITS', 'RESULTS_NOT_FOUND', 'UcnComponentSource',
           'open_component', 'read_icbund', 'discover_transport', 'component_dataset']
