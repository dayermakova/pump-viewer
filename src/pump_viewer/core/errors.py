"""Explicit contract errors; all derive from PumpViewerError."""


class PumpViewerError(Exception):
    """Base error for the domain model."""


class GeometryError(PumpViewerError, ValueError):
    """Invalid cell geometry, unsupported confining beds or transform."""


class DimensionMismatchError(PumpViewerError, ValueError):
    """An array, grid or source has incompatible dimensions."""


class IncompleteDatasetError(PumpViewerError, ValueError):
    """Required dataset data or time records are missing or invalid."""
