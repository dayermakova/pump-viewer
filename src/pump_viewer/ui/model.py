"""UI-only scenario loading, explicit baseline provenance and frame computation."""
from __future__ import annotations
from dataclasses import dataclass
from pathlib import Path
import numpy as np
from pump_viewer.core.source_identity import snapshot, assert_unchanged, sha256_file
from pump_viewer.core import ArrayHeadSource, ModelDataset, ModelMetadata, TimeAxis, TimePoint
from pump_viewer.analysis import BaselineMapping, DrawdownService, HeadValidity
from pump_viewer.io.pmwin import PmwinAdapter
from pump_viewer.io.modflow import ModflowBinaryHeadSource


FIRST_SAVED_REFERENCE = '@first-saved'


def reference_label(baseline):
    if baseline is None:
        return 'No reference heads'
    return baseline.metadata.geometry_provenance.get('reference_label', 'User-supplied reference heads')


def reference_short(baseline):
    if baseline is None:
        return 'no reference'
    return baseline.metadata.geometry_provenance.get('reference_short', 'external reference')


def load_baseline(pumping: ModelDataset, path: str | Path) -> ModelDataset:
    """Load exactly one explicit reference state on the structured model grid.

    Tokens: @first-saved, @strt, @saved:INDEX:TOTIM, @steady:INDEX:TOTIM.
    An external NPZ contains natural_heads; binary HEAD contains one full state.
    All are user-supplied/selected references, not proof of natural conditions.
    Never infer STRT or guess time correspondence.
    """
    token = str(path)
    if token == FIRST_SAVED_REFERENCE or token == '@strt' or token.startswith(('@saved:', '@steady:')):
        axis0 = pumping.heads.time_axis
        if token == '@strt':
            heads = pumping.metadata.starting_heads
            if heads is None:
                raise ValueError('Starting heads are not available for this model')
            point = TimePoint(0, 0, 0., 0., 0)
            short = 'STRT (initial heads)'
            label = 'Reference: user-selected STRT / initial heads (not proven natural background)'
            fmt = 'explicit-starting-reference'
        else:
            if token == FIRST_SAVED_REFERENCE:
                index = 0
                short_prefix = 'first saved TOTIM'
                fmt = 'first-saved-reference'
            else:
                # Store the selected exact frame, not a nearest-time match. Index
                # and TOTIM both travel through the CLI/GUI and export worker.
                parts = token.split(':')
                if len(parts) != 3:
                    raise ValueError('Reference syntax: @saved:INDEX:TOTIM or @steady:INDEX:TOTIM (zero-based INDEX)')
                index = int(parts[1]); point = axis0.by_index(index)
                if float(parts[2]) != point.totim:
                    raise ValueError('Selected reference TOTIM no longer matches the saved frame')
                if parts[0] == '@steady':
                    if point.kper not in pumping.metadata.steady_periods:
                        raise ValueError('Selected saved frame is not in a confirmed steady input period')
                    short_prefix = 'steady-period TOTIM'
                else:
                    short_prefix = 'saved TOTIM'
                fmt = 'selected-saved-reference'
            point = axis0.by_index(index)
            heads = pumping.get_heads(index)
            short = f'{short_prefix} {point.totim:g}'
            label = f'Reference: {short} {axis0.unit.value} (not proven natural background)'
            if token == FIRST_SAVED_REFERENCE:
                label = f'Reference: first saved TOTIM {point.totim:g} {axis0.unit.value} (not natural background)'
        if np.shape(heads) != pumping.grid.shape:
            raise ValueError('Reference dimensions differ from the model grid')
        axis = TimeAxis((point,), axis0.unit)
        source = ArrayHeadSource(np.ma.asarray(heads, dtype=np.float64).filled(np.nan)[None], axis)
        metadata = ModelMetadata(name=f'{pumping.metadata.name} reference',
            source_format=fmt, length_unit=pumping.metadata.length_unit,
            time_unit=pumping.metadata.time_unit, source_files=pumping.metadata.source_files,
            vtk_source_identity=pumping.metadata.vtk_source_identity,
            vtk_dependencies_complete=pumping.metadata.vtk_dependencies_complete,
            geometry_provenance={'head_scenario':'explicit reference; no natural state assumed',
                                 'reference_label':label, 'reference_short':short, 'reference_token':token},
            hdry=pumping.metadata.hdry, hnoflo=pumping.metadata.hnoflo)
        base = ModelDataset(pumping.grid, pumping.transform, pumping.boundaries, source, metadata)
        base.validate()
        return base
    if token.startswith('@'):
        raise ValueError('Unknown drawdown reference: '+token)
    path = Path(path).absolute()
    identity = snapshot((path,))
    digest = sha256_file(path)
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

    metadata = ModelMetadata(name=f'{pumping.metadata.name} external reference',
        source_format='natural-heads-npz' if path.suffix.lower()=='.npz' else 'steady-binary-heads', length_unit=pumping.metadata.length_unit,
        time_unit=pumping.metadata.time_unit, source_files=(str(path),),
        source_hashes={str(path): digest}, vtk_source_identity=identity, vtk_dependencies_complete=True,
        geometry_provenance={'head_scenario':provenance,
                             'reference_label':f'Reference: external heads {path.name} (user supplied)',
                             'reference_short':f'external {path.name}'},
        hdry=pumping.metadata.hdry, hnoflo=pumping.metadata.hnoflo)
    baseline = ModelDataset(pumping.grid, pumping.transform, pumping.boundaries,
                            source, metadata)
    try:
        baseline.validate()
        assert_unchanged(identity)
        return baseline
    except BaseException:
        baseline.close()
        raise


def open_scenario(directory: str | Path, baseline_path: str | Path | None = None, *, hdry=None):
    pump = PmwinAdapter(directory).load(hdry=hdry)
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
