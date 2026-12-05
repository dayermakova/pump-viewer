"""Read-only PMWIN project loader; binary heads delegated to module B."""
from __future__ import annotations
import hashlib
from pathlib import Path
import numpy as np
from pump_viewer.core import (BoundaryConditions, GridTransform, ModelDataset,
                              ModelMetadata, TimeUnit, IncompleteDatasetError)
from pump_viewer.io.modflow import ModflowBinaryHeadSource
from pump_viewer.analysis.work import checkpoint
from ._text_arrays import PmwinFormatError
from .discret_reader import PmwinDiscretReader
from .geometry_reader import PmwinLayerGeometry
from .ibound_reader import PmwinIboundReader
from .porosity import read_effective_porosity

_TIME = {0:TimeUnit.UNKNOWN,1:TimeUnit.SECONDS,2:TimeUnit.MINUTES,
         3:TimeUnit.HOURS,4:TimeUnit.DAYS,5:TimeUnit.YEARS}


def _hash(path:Path)->str:
    digest=hashlib.sha256()
    with path.open('rb') as file:
        for block in iter(lambda:file.read(1024*1024),b''):
            checkpoint()
            digest.update(block)
    return digest.hexdigest()


class PmwinAdapter:
    """Load an unmodified directory. `heads_path` overrides auto-discovery.

    If there is no binary output, constructing a complete ModelDataset is
    impossible; failure is explicit rather than synthesizing heads from STRT.
    """
    def __init__(self, project_dir: str|Path):
        self.project_dir=Path(project_dir)
        self.geometry: PmwinLayerGeometry|None=None
        self.bas=None
        self.discret=None

    def load(self, heads_path: str|Path|None=None)->ModelDataset:
        directory=self.project_dir
        dis_file=directory/'discret.dat'; bas_file=directory/'bas.dat'
        checkpoint("Reading PMWIN grid and boundary conditions…")
        d=PmwinDiscretReader().read(dis_file)
        b=PmwinIboundReader().read(bas_file,expected_shape=(d.nlay,d.nrow,d.ncol),
                                    expected_nper=d.nper,expected_itmuni=d.itmuni)
        geometry=PmwinLayerGeometry.from_discret(d)
        grid=geometry.to_structured_grid(d)
        transform=GridTransform(grid=grid,x_origin=0,y_origin=0,rotation_deg=0,crs=None,
                                row_zero_north=True,col_zero_west=True)
        self.geometry=geometry;self.bas=b;self.discret=d
        if heads_path is None:
            options=[directory/'heads.dat',directory/'last_heads.bin']
            found=[p for p in options if p.is_file()]
            if not found:
                raise IncompleteDatasetError(f'{directory}: neither heads.dat nor last_heads.bin exists; cannot create ModelDataset')
            heads_file=found[0]
        else:
            heads_file=Path(heads_path)
        if d.itmuni not in _TIME:
            raise PmwinFormatError(f'{dis_file}: unsupported ITMUNI={d.itmuni}')
        warnings=[]
        if d.lenuni==0:
            warnings.append('LENUNI=0: length is unspecified in discret.dat; interpreted as metres by project convention')
        elif d.lenuni!=2:
            raise PmwinFormatError(f'{dis_file}: LENUNI={d.lenuni} is not metre units; conversion not implemented')
        if any(p.flag=='SS' for p in d.stress_periods):
            warnings.append('discret.dat contains SS flag; mm4 BCF5 listing reports TRANSIENT SIMULATION (applies only to byte-verified mm4)')
        if heads_file.name=='last_heads.bin':
            warnings.append('Only last_heads.bin is present: one recorded frame, not a full 180-step heads.dat')
        if transform.crs is None:
            warnings.append('Local model coordinates only: CRS and geographic origin are unconfirmed; origin=(0,0)')
        # Only a byte-identical, verified mm4 input pair qualifies for the
        # external BCF5/output.dat evidence supporting HDRY and transient mode.
        checkpoint("Checking model input files…")
        dis_sha=_hash(dis_file); bas_sha=_hash(bas_file)
        mm4=(dis_sha=='147e3d29d388b1c08994e7bed90b8ad555f8d0e3f87c22e534e9947388fb69b1'
             and bas_sha=='5d79ceb496105cc8173d651e18aa841ac251c82c8fcda58304b945b26fd4684c')
        if mm4 and not any(p.flag=='SS' for p in d.stress_periods):
            raise PmwinFormatError(f'{dis_file}: verified mm4 has changed stress period metadata')
        if mm4 and not np.isclose(b.hnoflo,-999.99,rtol=0,atol=1e-8):
            raise PmwinFormatError(f'{bas_file}: mm4 HNOFLO expected -999.99, found {b.hnoflo}')
        provenance=dict(d.sources)
        provenance.update(b.sources)
        provenance['laycbd']=f'{dis_file}; header line 3; confirmed: parsed file'
        provenance['stress_periods']=f'{dis_file}; final period records; confirmed: parsed file; SS/TR are literal file flags'
        provenance['heads']=f'{heads_file}; ModflowBinaryHeadSource (module B); confirmed: indexed binary output'
        provenance['transform']='local SW origin (0,0), north-first rows; mm4 convention; CRS unconfirmed'
        if mm4:
            provenance['hdry']='-1e30; independently documented BCF5/output.dat listing for mm4 (not read here)'
            provenance['hnoflo']+= '; corroborated by mm4 listing'
        porosity, porosity_source, porosity_path = read_effective_porosity(directory, grid, b.ibound)
        files=(dis_file,bas_file,heads_file) + ((porosity_path,) if porosity_path else ())
        if porosity_path:
            provenance['effective_porosity'] = porosity_source
        checkpoint("Checking saved head file…")
        metadata=ModelMetadata(name=directory.name or 'PMWIN',source_format='pmwin-mm4' if mm4 else 'pmwin',
                               length_unit='metres (project convention)' if d.lenuni==0 else 'metres (LENUNI=2)',
                               time_unit=_TIME[d.itmuni],source_files=tuple(str(f) for f in files),
                               source_hashes={str(dis_file):dis_sha,str(bas_file):bas_sha,str(heads_file):_hash(heads_file)},warnings=tuple(warnings),
                               geometry_provenance=provenance,adapter_version='pmwin-c/1.0',
                               hdry=-1e30 if mm4 else None,hnoflo=b.hnoflo,
                               effective_porosity=porosity, porosity_source=porosity_source,
                               starting_heads=b.strt,
                               steady_periods=() if mm4 else tuple(i for i,p in enumerate(d.stress_periods) if p.flag=='SS'))
        # Parsing/header checks are performed by module B, not replicated here.
        checkpoint("Indexing saved head times and layers…")
        source=ModflowBinaryHeadSource(heads_file,nlay=d.nlay,nrow=d.nrow,ncol=d.ncol,
                                       time_unit=_TIME[d.itmuni],strict=True)
        try:
            if source.index.incomplete_frames:
                raise IncompleteDatasetError(f'{heads_file}: incomplete binary head frames')
            for frame in source.index.frames:
                if frame.kper>=d.nper or frame.kstp>=d.stress_periods[frame.kper].nstp:
                    raise PmwinFormatError(f'{heads_file}: KPER/KSTP outside discret.dat stress periods')
                if frame.totim>sum(p.perlen for p in d.stress_periods)+1e-5:
                    raise PmwinFormatError(f'{heads_file}: TOTIM outside discret.dat time range')
            dataset=ModelDataset(grid,transform,BoundaryConditions(b.ibound),source,metadata)
            # Binary source validates the strict header index, without reading
            # every payload. On-demand reads retain truncation checks.
            dataset.validate()
            return dataset
        except BaseException:
            source.close()
            raise


def load_pmwin_project(directory: str|Path, heads_path: str|Path|None=None)->ModelDataset:
    return PmwinAdapter(directory).load(heads_path=heads_path)
