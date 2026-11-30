"""Retain raw layer surfaces; convert without flipping MODFLOW rows."""
from dataclasses import dataclass,field
import numpy as np
from pump_viewer.core import StructuredGrid,GeometryError
from .discret_reader import PmwinDiscret

@dataclass
class PmwinLayerGeometry:
    top: np.ndarray
    botm: np.ndarray
    sources: dict[str,str]=field(default_factory=dict)
    independent_layer_tops: np.ndarray|None=None

    @classmethod
    def from_discret(cls,d):
        return cls(d.top.copy(),d.botm.copy(),dict(d.sources))

    def to_structured_grid(self,d:PmwinDiscret):
        if self.independent_layer_tops is not None:
            expected=np.concatenate((self.top[None],self.botm[:-1]))
            if not np.array_equal(self.independent_layer_tops,expected):
                raise GeometryError('independent tops disagree with contiguous geometry')
        grid=StructuredGrid(d.nlay,d.nrow,d.ncol,d.delr.copy(),d.delc.copy(),self.top.copy(),self.botm.copy(),d.laycbd.copy())
        grid.validate()
        return grid
