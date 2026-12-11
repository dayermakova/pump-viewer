"""Configuration and saved-state selection for structured VTK export."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import math
import os

from pump_viewer.core import ModelDataset, StructuredGrid
from pump_viewer.core.time_axis import TimeAxis


@dataclass(frozen=True)
class VTKTimeSelection:
    start_totim: float | None = None
    end_totim: float | None = None
    stride: int = 1
    single_totim: float | None = None
    single_index: int | None = None


@dataclass(frozen=True)
class VTKExportSpec:
    destination: Path
    fields: tuple[str, ...] = ('head',)
    times: VTKTimeSelection = VTKTimeSelection()
    layers: tuple[int, ...] | None = None  # one-based, in source order
    encoding: str = 'binary'
    compression: str = 'zlib'
    hdry: float | None = None  # optional export-local user-confirmed marker


def require_structured_heads(dataset: ModelDataset) -> None:
    if not isinstance(dataset.grid, StructuredGrid):
        raise ValueError('VTK export currently supports structured DIS grids only (not DISV/DISU).')
    if (getattr(dataset.metadata, 'quantity', None) or 'head') != 'head':
        raise ValueError('Only hydraulic-head datasets are supported by this VTK exporter.')


def resolve_export_times(axis: TimeAxis, selection: VTKTimeSelection) -> tuple[int, ...]:
    """Return source frame indices; never resample or infer a missing TOTIM."""
    validate_time_selection(selection)
    axis.validate()
    times = tuple(p.totim for p in axis.points)
    if any(b <= a for a, b in zip(times, times[1:])):
        raise ValueError('VTK time series requires strictly increasing unique saved TOTIM values.')
    if type(selection.stride) is not int or selection.stride < 1:
        raise ValueError('Time stride must be a positive integer.')
    for value in (selection.start_totim, selection.end_totim, selection.single_totim):
        if value is not None and (isinstance(value, bool) or not math.isfinite(value)):
            raise ValueError('Time limits must be finite numbers.')
    if selection.single_index is not None:
        if selection.single_index >= len(times):
            raise ValueError("Saved state index outside time axis.")
        return (selection.single_index,)
    if selection.single_totim is not None:
        if selection.start_totim is not None or selection.end_totim is not None or selection.stride != 1:
            raise ValueError('A single TOTIM cannot be combined with a range or stride.')
        try:
            return (times.index(selection.single_totim),)
        except ValueError:
            raise ValueError(f'TOTIM {selection.single_totim:g} is not a saved state.') from None
    start = times[0] if selection.start_totim is None else selection.start_totim
    end = times[-1] if selection.end_totim is None else selection.end_totim
    if start > end or start < times[0] or end > times[-1]:
        raise ValueError(f'Time range must be ordered and within saved TOTIM {times[0]:g}–{times[-1]:g}.')
    indices = tuple(i for i, t in enumerate(times) if start <= t <= end)[::selection.stride]
    if not indices:
        raise ValueError('The selected time range contains no saved states.')
    return indices


def selected_layers(grid: StructuredGrid, layers: tuple[int, ...] | None) -> tuple[int, ...]:
    result = tuple(range(1, grid.nlay + 1)) if layers is None else tuple(layers)
    if not result or any(type(k) is not int or not 1 <= k <= grid.nlay for k in result):
        raise ValueError(f'Select at least one layer in 1..{grid.nlay}.')
    if len(set(result)) != len(result):
        raise ValueError('Layer selection contains duplicates.')
    return tuple(sorted(result))


def validate_hdry(value):
    if value is not None and (isinstance(value, bool) or not math.isfinite(value)):
        raise ValueError('HDRY must be a finite number or empty.')
    return value


def validate_export_spec(dataset: ModelDataset, spec: VTKExportSpec, *, baseline=None, mapping=None) -> VTKExportSpec:
    require_structured_heads(dataset)
    validate_hdry(spec.hdry)
    fields = tuple(spec.fields)
    if not fields or len(set(fields)) != len(fields) or not set(fields) <= {'head', 'drawdown'}:
        raise ValueError('Select hydraulic head and/or drawdown. Other fields are not supported yet.')
    if 'drawdown' in fields and (baseline is None or mapping is None):
        raise ValueError('Drawdown export requires an explicit reference (choose one in Analysis → Drawdown reference).')
    if spec.encoding not in ('binary', 'ascii') or spec.compression not in ('none', 'zlib'):
        raise ValueError('Supported encodings: binary/ASCII; compression: ZLIB/none.')
    if spec.encoding == 'ascii' and spec.compression != 'none':
        raise ValueError('ASCII export cannot be compressed.')
    resolve_export_times(dataset.heads.time_axis, spec.times)
    layers = selected_layers(dataset.grid, spec.layers)
    path = Path(spec.destination).expanduser().absolute()
    if not path.name or not path.parent.is_dir():
        raise ValueError('Choose a new output directory inside an existing parent directory.')
    path = path.parent.resolve() / path.name
    if os.path.lexists(path):
        raise FileExistsError(f'Output already exists: {path}. Choose a new directory.')
    return VTKExportSpec(path, fields, spec.times, layers, spec.encoding, spec.compression, spec.hdry)


def estimate_export_size(dataset: ModelDataset, spec: VTKExportSpec) -> int:
    """Conservative raw-binary estimate, with eight unique vertices per cell.

    This is not a compressed-size prediction or a guarantee of available disk space.
    """
    count = dataset.grid.nrow * dataset.grid.ncol * len(selected_layers(dataset.grid, spec.layers))
    frames = len(resolve_export_times(dataset.heads.time_axis, spec.times))
    # XYZ, connectivity/offset/type, static IDs/elevations/domain/masks,
    # double head/reference/drawdown and validity flags, plus header margin.
    per_cell = 8 * 3 * 8 + 9 * 8 + 1 + 80 + 8 + (25 if 'drawdown' in spec.fields else 0)
    return frames * (count * per_cell + 65536)


def validate_time_selection(selection):
    if type(selection.stride) is not int or selection.stride < 1:
        raise ValueError('Time stride must be a positive integer.')
    for value in (selection.start_totim, selection.end_totim, selection.single_totim):
        if value is not None and (isinstance(value, bool) or not math.isfinite(value)):
            raise ValueError('Time limits must be finite numbers.')
    if selection.single_index is not None and (type(selection.single_index) is not int or selection.single_index < 0):
        raise ValueError('Saved index must be a nonnegative integer.')
    if selection.single_index is not None or selection.single_totim is not None:
        if (selection.single_index is not None and selection.single_totim is not None) or selection.start_totim is not None or selection.end_totim is not None or selection.stride != 1:
            raise ValueError('Single saved state cannot be combined with a range or stride.')
    if selection.start_totim is not None and selection.end_totim is not None and selection.start_totim > selection.end_totim:
        raise ValueError('Time range must be ordered.')


def estimate_peak_ram(dataset, spec):
    """Planning estimate, not a process memory bound; includes full head frames."""
    n = dataset.grid.nrow * dataset.grid.ncol * len(selected_layers(dataset.grid, spec.layers))
    return n * 1800 + math.prod(dataset.grid.shape) * 80 + 64 * 1024**2


def validate_cli_options(spec):
    validate_hdry(spec.hdry)
    validate_time_selection(spec.times)
    if spec.encoding == 'ascii' and spec.compression != 'none':
        raise ValueError('ASCII export cannot be compressed.')
    if len(set(spec.fields)) != len(spec.fields):
        raise ValueError('Duplicate fields.')
    if spec.layers is not None and (any(k < 1 for k in spec.layers) or len(set(spec.layers)) != len(spec.layers)):
        raise ValueError('Layers must be positive and unique.')
    path = Path(spec.destination).expanduser().absolute()
    if not path.name or not path.parent.is_dir():
        raise ValueError('Choose a new directory in an existing parent.')
    if os.path.lexists(path):
        raise FileExistsError(f'Output already exists: {path}')
