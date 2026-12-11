"""Read-only PMWIN project loader; binary heads delegated to module B."""
from __future__ import annotations
import hashlib
import os
import json
from pathlib import Path
import numpy as np
from pump_viewer.core.source_identity import snapshot, assert_unchanged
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
        self.project_dir=Path(project_dir).expanduser().absolute()
        self.geometry: PmwinLayerGeometry|None=None
        self.bas=None
        self.discret=None

    def load(self, heads_path: str|Path|None=None, *, hdry: float|None=None)->ModelDataset:
        directory=self.project_dir
        dis_file=directory/'discret.dat'; bas_file=directory/'bas.dat'
        checkpoint("Reading PMWIN grid and boundary conditions…")
        original=snapshot((dis_file, bas_file))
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
        original.update(snapshot((heads_file,)))
        if hdry is not None and not np.isfinite(hdry):
            raise ValueError("HDRY must be finite")
        if d.itmuni not in _TIME:
            raise PmwinFormatError(f'{dis_file}: unsupported ITMUNI={d.itmuni}')
        warnings=[]
        if d.lenuni==0:
            warnings.append('LENUNI=0: length is unspecified in discret.dat; interpreted as metres by project convention')
        elif d.lenuni!=2:
            raise PmwinFormatError(f'{dis_file}: LENUNI={d.lenuni} is not metre units; conversion not implemented')
        if any(p.flag=='SS' for p in d.stress_periods):
            warnings.append('SS is the literal input flag; verify solver listing before interpreting steady conditions.')
        if heads_file.name=='last_heads.bin':
            warnings.append('Only the available binary saved states are used.')
        warnings.append('Local model coordinates; CRS and geographic origin unconfirmed.')
        dis_sha=_hash(dis_file); bas_sha=_hash(bas_file)
        profile = {}
        profile_path = os.environ.get('PV_PMWIN_PROFILE')
        if profile_path:
            profile_path = Path(profile_path).expanduser().absolute()
            original.update(snapshot((profile_path,)))
            profile = json.loads(profile_path.read_text())
            if profile.get('dis_sha256') != dis_sha or profile.get('bas_sha256') != bas_sha:
                raise ValueError('Local PMWIN profile does not match the model input files.')
            if hdry is None and profile.get('hdry') is not None:
                hdry = float(profile['hdry'])
                if not np.isfinite(hdry):
                    raise ValueError('Profile HDRY must be finite')
        steady = tuple(profile.get('steady_periods', ()))
        if any(type(i) is not int or i < 0 or i >= d.nper or d.stress_periods[i].flag != 'SS' for i in steady):
            raise ValueError('Invalid confirmed steady periods in local profile.')
        provenance=dict(d.sources)
        provenance.update(b.sources)
        provenance['laycbd']=f'{dis_file}; header line 3; confirmed: parsed file'
        provenance['stress_periods']=f'{dis_file}; final period records; confirmed: parsed file; SS/TR are literal file flags'
        provenance['heads']=f'{heads_file}; ModflowBinaryHeadSource (module B); confirmed: indexed binary output'
        provenance['transform']='local SW origin, north-first rows; CRS unconfirmed'
        if hdry is not None:
            provenance['hdry']='user-confirmed solver marker'
        else:
            warnings.append('HDRY unknown; confirm the marker from solver documentation before scientific use.')
        for key in ('section_target_layers', 'section_checked_layers'):
            if key in profile:
                layers = profile[key]
                if not isinstance(layers,list) or not layers or any(type(k) is not int or not 0 <= k < d.nlay for k in layers):
                    raise ValueError('Invalid local profile layer selection')
                provenance[key] = ','.join(map(str,layers))
        if 'layer_type' in profile:
            provenance['layer_type'] = str(profile['layer_type'])
        porosity, porosity_source, porosity_path = read_effective_porosity(directory, grid, b.ibound)
        files=(dis_file,bas_file,heads_file) + ((porosity_path,) if porosity_path else ())
        if porosity_path:
            provenance['effective_porosity'] = porosity_source
        checkpoint("Checking saved head file…")
        metadata=ModelMetadata(name=directory.name or 'PMWIN',source_format='pmwin',
                               length_unit='metres (project convention)' if d.lenuni==0 else 'metres (LENUNI=2)',
                               time_unit=_TIME[d.itmuni],source_files=tuple(str(f) for f in files),
                               source_hashes={str(dis_file):dis_sha,str(bas_file):bas_sha,str(heads_file):_hash(heads_file)},warnings=tuple(warnings),
                               geometry_provenance=provenance,adapter_version='pmwin-c/1.0',
                               hdry=hdry,hnoflo=b.hnoflo,
                               effective_porosity=porosity, porosity_source=porosity_source,
                               starting_heads=b.strt,
                               steady_periods=steady, vtk_source_identity=original, vtk_dependencies_complete=True)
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
            assert_unchanged(original)
            source.assert_source_identity()
            return dataset
        except BaseException:
            source.close()
            raise


def load_pmwin_project(directory: str|Path, heads_path: str|Path|None=None, *, hdry=None)->ModelDataset:
    return PmwinAdapter(directory).load(heads_path=heads_path, hdry=hdry)
