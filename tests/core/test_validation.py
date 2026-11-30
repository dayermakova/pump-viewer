import numpy as np
import pytest
from pump_viewer.core import (ArrayHeadSource, BoundaryConditions, DimensionMismatchError,
    GridTransform, ModelDataset, ModelMetadata, StructuredGrid, TimeAxis, TimePoint,
    TimeUnit, IncompleteDatasetError)


def make_dataset():
    g = StructuredGrid(3, 4, 2, [10, 15], [3, 4, 5, 6], np.full((4, 2), 100),
                       np.stack([np.full((4, 2), z) for z in (90, 80, 70)]))
    axis = TimeAxis((TimePoint(0, 0, 1, 1, 0), TimePoint(0, 1, 1, 2, 1)), TimeUnit.DAYS)
    source = ArrayHeadSource(np.ones((2, 3, 4, 2)), axis)
    return ModelDataset(g, GridTransform(g), BoundaryConditions(np.ones((3, 4, 2), dtype=int)),
                        source, ModelMetadata("synthetic", "synthetic", "m", TimeUnit.DAYS))


def test_dataset_valid_and_accessors():
    ds = make_dataset()
    ds.validate()
    assert ds.get_heads(0).shape == (3, 4, 2)
    assert ds.get_layer_heads(1, 2).shape == (4, 2)
    assert ds.metadata.hdry is None and ds.metadata.hnoflo is None
    ds.baseline = ds.heads
    ds.validate()
    ds.close()


def test_ibound_mismatch():
    ds = make_dataset()
    ds.boundaries = BoundaryConditions(np.ones((3, 2, 4), dtype=int))
    with pytest.raises(DimensionMismatchError, match="IBOUND"):
        ds.validate()


def test_source_mismatch():
    ds = make_dataset()
    ds.heads = ArrayHeadSource(np.ones((2, 3, 2, 4)), ds.heads.time_axis)
    with pytest.raises(DimensionMismatchError, match="heads frame 0"):
        ds.validate()


def test_baseline_mismatch():
    ds = make_dataset()
    ds.baseline = ArrayHeadSource(np.ones((2, 3, 5, 2)), ds.heads.time_axis)
    with pytest.raises(DimensionMismatchError, match="baseline frame 0"):
        ds.validate()


def test_missing_data_and_wrong_unit():
    ds = make_dataset()
    ds.heads = None
    with pytest.raises(IncompleteDatasetError, match="heads"):
        ds.validate()
    ds = make_dataset()
    ds.metadata.time_unit = TimeUnit.HOURS
    with pytest.raises(IncompleteDatasetError, match="time unit"):
        ds.validate()


def test_transform_must_reference_grid():
    ds = make_dataset()
    other = make_dataset()
    ds.transform = other.transform
    with pytest.raises(DimensionMismatchError, match="transform.grid"):
        ds.validate()
