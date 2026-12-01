"""Structured MODFLOW binary-head readers."""
from .binary_probe import (AmbiguousBinaryHeadError, BinaryHeadError, BinaryHeadFormat,
                           BinaryHeadProbe, ProbeResult, RawHeadRecord)
from .head_index import HeadFrame, HeadRecord, HeadRecordIndex, IncompleteFrameError
from .head_reader import ModflowBinaryHeadSource

__all__ = ['AmbiguousBinaryHeadError', 'BinaryHeadError', 'BinaryHeadFormat',
           'BinaryHeadProbe', 'ProbeResult', 'RawHeadRecord', 'HeadFrame',
           'HeadRecord', 'HeadRecordIndex', 'IncompleteFrameError',
           'ModflowBinaryHeadSource']

from .detector import ModelFormatDetector, LegacyModflowError
from .legacy_adapter import LegacyModflowAdapter, load_modflow_project
from .flopy_converter import FloPyDatasetConverter
__all__ += ['ModelFormatDetector', 'LegacyModflowError', 'LegacyModflowAdapter',
            'load_modflow_project', 'FloPyDatasetConverter']

# Shared implementation for I and future J, not a second CBC reader.
from pump_viewer.io.budget import CellByCellBudgetSource
__all__ += ['CellByCellBudgetSource']

from .mf6_adapter import MF6Adapter, MF6Error
__all__ += ["MF6Adapter", "MF6Error"]
