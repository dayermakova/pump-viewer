"""Computed ground deformation (MODFLOW IBS / SUB / SWT output) — read-only, UI-free.

Nothing is derived from heads or Δh; no solver; signs and values are kept as stored.
"""
from .model import (COMPACTION, SUBSIDENCE, COMPACTION_NOT_FOUND, SUBSIDENCE_NOT_FOUND, SIM_UNAVAILABLE,
                    SIGN_WARNING, DeformationEntry, DeformationResult, DeformationInventory,
                    DeformationFileError)
from .binary import scan_records, build_result, DeformationSource
from .discover import discover_deformation, deformation_dataset

__all__ = ['COMPACTION', 'SUBSIDENCE', 'COMPACTION_NOT_FOUND', 'SUBSIDENCE_NOT_FOUND', 'SIM_UNAVAILABLE',
           'SIGN_WARNING', 'DeformationEntry', 'DeformationResult', 'DeformationInventory',
           'DeformationFileError', 'scan_records', 'build_result', 'DeformationSource',
           'discover_deformation', 'deformation_dataset']
