"""Contract checks shared by dataset implementations."""

import numpy as np
from numpy.typing import NDArray
from .errors import DimensionMismatchError, IncompleteDatasetError
from .heads import HeadDataSource
from .time_axis import TimeUnit


def check_source(source: HeadDataSource, expected_shape: tuple[int, int, int], name: str) -> None:
    if source is None:
        raise IncompleteDatasetError(f"{name} source is missing")
    try:
        axis = source.time_axis
        axis.validate()
        validate_index = getattr(source, "validate_index", None)
        if callable(validate_index):
            validate_index(expected_shape)
            return
        for idx in range(len(axis)):
            frame: NDArray = np.asarray(source.read_frame(idx))
            if frame.shape != expected_shape:
                raise DimensionMismatchError(
                    f"{name} frame {idx}: expected {expected_shape}, got {frame.shape}")
            if frame.dtype.kind not in "iuf":
                raise IncompleteDatasetError(f"{name} frame {idx}: nonnumeric dtype {frame.dtype}")
    except (DimensionMismatchError, IncompleteDatasetError):
        raise
    except (AttributeError, IndexError, TypeError, ValueError) as exc:
        raise IncompleteDatasetError(f"{name} source is incomplete: {exc}") from exc


def check_units(metadata_unit: TimeUnit, axis_unit: TimeUnit, source_name: str) -> None:
    if metadata_unit != axis_unit:
        raise IncompleteDatasetError(
            f"{source_name} time unit {axis_unit!s} disagrees with metadata {metadata_unit!s}")
