"""Physical 500 m scale and north orientation independent of VTK/VE.

All length measurements are in the model's adopted length units (metres for external-project).
The reference origin is outside the west edge of the model.  An X/Y rotation
is applied by the shared GridTransform; render coordinates never change data.
"""
from __future__ import annotations
import numpy as np


def reference_geometry(dataset, *, target_length=500.0, outside_fraction=0.06):
    """Return (start_xyz, end_xyz, north_tip_xyz, length) in world coordinates.

    A short synthetic grid uses a shorter reference to avoid overwhelming the
    scene, but for a large synthetic grid the line follows the selected nice length.
    """
    width = float(np.sum(dataset.grid.delr))
    height = float(np.sum(dataset.grid.delc))
    length = min(float(target_length), width / 4.0)
    # Offset the entire line to the west, including its east endpoint.
    x0 = -(length + width * float(outside_fraction))
    y0 = height * 0.11
    transform = dataset.transform
    start_xy = np.asarray(transform.model_to_world(x0, y0), dtype=float)
    end_xy = np.asarray(transform.model_to_world(x0 + length, y0), dtype=float)
    north_xy = np.asarray(transform.model_to_world(x0, y0 + min(height / 8.0, 200.)), dtype=float)
    return (np.r_[start_xy, 0.], np.r_[end_xy, 0.],
            np.r_[north_xy, 0.], length)
