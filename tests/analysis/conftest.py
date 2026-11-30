"""Strictly synthetic datasets: no model files are accessed."""

import numpy as np
import pytest
from pump_viewer.core import (ArrayHeadSource, BoundaryConditions, GridTransform,
    ModelDataset, ModelMetadata, StructuredGrid, TimeAxis, TimePoint, TimeUnit)


@pytest.fixture
def make_dataset():
    def factory(frames, *, ibound=None, hdry=-1e30, hnoflo=-999.99,
                delr=None, origin=(0., 0.), rotation=0., length='m',
                time=TimeUnit.DAYS, provenance=None, top=None, botm=None,
                row_zero_north=True):
        frames = np.asarray(frames)
        _, nlay, nrow, ncol = frames.shape
        grid = StructuredGrid(nlay, nrow, ncol,
            np.ones(ncol) if delr is None else delr,
            np.ones(nrow), np.full((nrow,ncol), 200.) if top is None else top,
            np.stack([np.full((nrow,ncol), 200.-10*(k+1)) for k in range(nlay)])
              if botm is None else botm)
        axis = TimeAxis(tuple(TimePoint(k, 0, float(k+1), float(k+1), k)
                              for k in range(len(frames))), time)
        return ModelDataset(grid, GridTransform(grid, *origin, rotation_deg=rotation,
            row_zero_north=row_zero_north),
            BoundaryConditions(np.ones(grid.shape, dtype=int) if ibound is None else ibound),
            ArrayHeadSource(frames, axis),
            ModelMetadata('synthetic', 'synthetic', length, time,
                geometry_provenance={} if provenance is None else provenance,
                hdry=hdry, hnoflo=hnoflo))
    return factory
