import numpy as np
from pump_viewer.io.modflow import load_modflow_project
from pump_viewer.core import TimeUnit


def test_mf2005_synthetic_geometry_heads_time(synthetic):
    nam = synthetic()
    dataset = load_modflow_project(nam.parent)
    try:
        assert dataset.grid.shape == (1, 2, 3)
        np.testing.assert_array_equal(dataset.grid.delr, [10, 20, 30])
        np.testing.assert_array_equal(dataset.grid.delc, [4, 8])
        assert dataset.transform.cell_center(0, 0) == (5., 10.)
        assert dataset.boundaries.ibound[0, 0, 0] == -1
        assert dataset.boundaries.ibound[0, 1, 2] == 0
        assert dataset.metadata.hdry == -777.
        assert dataset.metadata.hnoflo == -888.
        assert dataset.metadata.source_format == 'mf2005'
        assert dataset.heads.time_axis.unit == TimeUnit.DAYS
        assert len(dataset.heads.time_axis) == 2
        assert [p.kper for p in dataset.heads.time_axis.points] == [0, 1]
        assert [p.totim for p in dataset.heads.time_axis.points] == [1., 1.]
        assert [p.sequence_id for p in dataset.heads.time_axis.points] == [0, 1]
        assert dataset.get_heads(0)[0, 0, 1] == -777.
        assert dataset.baseline is None
        assert 'layer_type' in dataset.metadata.geometry_provenance
    finally:
        dataset.close()
