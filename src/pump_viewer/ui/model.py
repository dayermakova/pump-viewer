"""UI-only scenario loading, explicit baseline provenance and frame computation."""
from __future__ import annotations
from dataclasses import dataclass
from pathlib import Path
import numpy as np
from pump_viewer.core import ArrayHeadSource, ModelDataset, ModelMetadata, TimeAxis, TimePoint
from pump_viewer.analysis import BaselineMapping, DrawdownService, HeadValidity
from pump_viewer.io.pmwin import PmwinAdapter
from pump_viewer.io.modflow import ModflowBinaryHeadSource


FIRST_SAVED_REFERENCE = '@first-saved'


def reference_label(baseline):
    if baseline is None:
        return 'No reference heads'
    return baseline.metadata.geometry_provenance.get('reference_label', 'User-supplied reference heads')


def load_baseline(pumping: ModelDataset, path: str | Path) -> ModelDataset:
    """NPZ: required natural_heads (nlay,nrow,ncol) or singleton time axis.

    Binary HEAD must contain exactly one full state. A supplied single-state
    binary is explicitly user-declared steady baseline (not independently proven
    natural conditions). Never infer STRT or guess time correspondence.
    """
    if str(path) == FIRST_SAVED_REFERENCE:
        point = pumping.heads.time_axis.by_index(0)
        axis = TimeAxis((point,), pumping.heads.time_axis.unit)
        source = ArrayHeadSource(np.asarray(pumping.get_heads(0))[None].copy(), axis)
        metadata = ModelMetadata(name=f'{pumping.metadata.name} first saved reference',
            source_format='first-saved-reference', length_unit=pumping.metadata.length_unit,
            time_unit=pumping.metadata.time_unit, source_files=pumping.metadata.source_files,
            geometry_provenance={'head_scenario':'relative saved-state reference (no natural state assumed)',
                                 'reference_label':f'Reference: first saved TOTIM {point.totim:g} {axis.unit.value} (not natural background)'},
            hdry=pumping.metadata.hdry, hnoflo=pumping.metadata.hnoflo)
        base = ModelDataset(pumping.grid, pumping.transform, pumping.boundaries, source, metadata)
        base.validate()
        return base
    path = Path(path)
    if path.suffix.lower() == '.npz':
        with np.load(path, allow_pickle=False) as archive:
            if 'natural_heads' not in archive.files:
                raise ValueError(f'{path}: required key natural_heads missing; available: {archive.files}')
            heads = np.asarray(archive['natural_heads'])
        if heads.shape == (1, *pumping.grid.shape):
            heads = heads[0]
        if heads.shape != pumping.grid.shape or heads.dtype.kind not in 'iuf':
            raise ValueError(f'{path}: expected one numeric natural_heads {pumping.grid.shape}, got {heads.shape}/{heads.dtype}')
        axis = TimeAxis((TimePoint(0, 0, 0., 0., 0),), pumping.heads.time_axis.unit)
        source = ArrayHeadSource(heads[None],axis)
        provenance = 'explicit natural_heads NPZ (user-supplied)'
    else:
        g = pumping.grid
        source = ModflowBinaryHeadSource(path,nlay=g.nlay,nrow=g.nrow,ncol=g.ncol,
                    time_unit=pumping.heads.time_axis.unit,strict=True)
        if len(source.time_axis)!=1:
            source.close()
            raise ValueError('Binary baseline must contain exactly one steady state; time-varying baseline requires explicit frame mapping')
        provenance = 'single-state binary heads (user-declared steady baseline)'

    metadata = ModelMetadata(name=f'{pumping.metadata.name} natural baseline',
        source_format='natural-heads-npz' if path.suffix.lower()=='.npz' else 'steady-binary-heads', length_unit=pumping.metadata.length_unit,
        time_unit=pumping.metadata.time_unit, source_files=(str(path),),
        geometry_provenance={'head_scenario':provenance},
        hdry=pumping.metadata.hdry, hnoflo=pumping.metadata.hnoflo)
    baseline = ModelDataset(pumping.grid, pumping.transform, pumping.boundaries,
                            source, metadata)
    try:
        baseline.validate()
        return baseline
    except BaseException:
        baseline.close()
        raise


def open_scenario(directory: str | Path, baseline_path: str | Path | None = None):
    pump = PmwinAdapter(directory).load()
    base = None
    try:
        base = load_baseline(pump, baseline_path) if baseline_path is not None else None
        mapping = BaselineMapping(steady_baseline_index=0) if base is not None else None
        if base is not None:
            report = DrawdownService().validate_pair(pump, base)
            if not report.ok:
                raise ValueError('Baseline incompatible: ' + '; '.join(report.violations))
        return pump, base, mapping
    except BaseException:
        if base is not None: base.close()
        pump.close()
        raise


@dataclass(frozen=True)
class FrameBundle:
    generation: int
    request_id: int
    time_index: int
    totim: float
    heads: np.ndarray
    drawdown: np.ma.MaskedArray | None
    valid_mask: np.ndarray


def compute_bundle(pump: ModelDataset, base: ModelDataset | None,
                   mapping: BaselineMapping | None, index: int,
                   generation: int, request_id: int) -> FrameBundle:
    heads = np.asanyarray(pump.get_heads(index), dtype=np.float64)
    from pump_viewer.qc import field_validity
    mask = field_validity(pump, heads).valid     # porosity: Zero/Suspect/Missing never valid (POR-01)
    dd = DrawdownService().calculate(pump, base, mapping, index) if base is not None else None
    return FrameBundle(generation, request_id, index,
        pump.heads.time_axis.by_index(index).totim, heads, dd, mask)


def open_modflow_scenario(nam_path: str | Path, baseline_path: str | Path | None = None):
    """Standard MODFLOW input, retaining the PMWIN scenario tuple contract."""
    from pump_viewer.io.modflow import load_modflow_project
    pump = load_modflow_project(nam_path)
    base = None
    try:
        base = load_baseline(pump, baseline_path) if baseline_path is not None else None
        mapping = BaselineMapping(steady_baseline_index=0) if base is not None else None
        if base is not None:
            report = DrawdownService().validate_pair(pump, base)
            if not report.ok:
                raise ValueError('Incompatible baseline: ' + '; '.join(report.violations))
        return pump, base, mapping
    except BaseException:
        if base is not None:
            base.close()
        pump.close()
        raise
