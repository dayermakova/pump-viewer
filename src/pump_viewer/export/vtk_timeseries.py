"""Transactional, sequential VTK writer; no rendering, Qt, or FFmpeg."""
from __future__ import annotations

import ctypes
from dataclasses import dataclass
import os
from pathlib import Path
import shutil
import sys
import tempfile
from threading import Event
import time
import logging
from pump_viewer.core.source_identity import assert_unchanged

import numpy as np
from vtkmodules.util.numpy_support import numpy_to_vtk
from vtkmodules.vtkIOXML import vtkXMLUnstructuredGridReader, vtkXMLUnstructuredGridWriter

from pump_viewer.analysis.work import Cancelled, checkpoint, work_scope
from .vtk_spec import resolve_export_times, validate_export_spec
from .vtk_geometry import build_vtk_geometry
from .vtk_fields import build_static_fields, build_frame_fields, capture_drawdown_reference
from .vtk_metadata import (attach_frame_metadata, build_export_metadata, collection_entry,
                           write_json, write_pvd)


@dataclass(frozen=True)
class VTKExportProgress:
    stage: str
    completed: int
    total: int
    totim: float | None
    elapsed: float
    bytes_written: int


@dataclass(frozen=True)
class VTKExportResult:
    directory: Path
    pvd: Path
    metadata: Path
    frame_count: int
    cell_count: int
    bytes_written: int
    elapsed: float


# Alias the existing cooperative cancellation type used by the readers.
VTKExportCancelled = Cancelled


def _set_cell_arrays(mesh, arrays):
    cd = mesh.GetCellData()
    count = mesh.GetNumberOfCells()
    for name, values in arrays.items():
        data = np.ascontiguousarray(values)
        if data.ndim != 1 or len(data) != count or data.dtype.kind not in 'iuf':
            raise ValueError(f'Invalid VTK cell array {name}: {data.shape}/{data.dtype}, expected ({count},)')
        arr = numpy_to_vtk(data, deep=True)
        arr.SetName(name)
        cd.RemoveArray(name)
        cd.AddArray(arr)


def write_vtu_frame(mesh, filename, *, encoding, compression):
    """Write one complete frame and check writer status and readable header."""
    writer = vtkXMLUnstructuredGridWriter()
    writer.SetFileName(str(filename))
    writer.SetInputData(mesh)
    writer.SetHeaderTypeToUInt64()
    writer.SetIdTypeToInt64()
    if encoding == 'ascii':
        writer.SetDataModeToAscii()
        writer.SetCompressorTypeToNone()
    else:
        writer.SetDataModeToAppended()
        writer.EncodeAppendedDataOff()  # native raw appended VTK XML, not base64 inflation
        if compression == 'zlib':
            writer.SetCompressorTypeToZLib()
            writer.SetCompressionLevel(5)
        else:
            writer.SetCompressorTypeToNone()
    errors = []
    writer.AddObserver('ErrorEvent', lambda *_: errors.append('VTK writer ErrorEvent'))
    if writer.Write() != 1 or writer.GetErrorCode() != 0 or errors:
        raise OSError(f'VTU write failed for {filename.name} (VTK error {writer.GetErrorCode()})')
    if not filename.is_file() or filename.stat().st_size == 0:
        raise OSError(f'VTU writer did not produce a nonempty file: {filename.name}')
    reader = vtkXMLUnstructuredGridReader()
    reader.SetFileName(str(filename))
    reader.AddObserver('ErrorEvent', lambda *_: errors.append('VTK reader ErrorEvent'))
    reader.Update()
    loaded = reader.GetOutput()
    if errors or reader.GetErrorCode() or loaded.GetNumberOfCells() != mesh.GetNumberOfCells() or loaded.GetNumberOfPoints() != mesh.GetNumberOfPoints():
        raise OSError(f'VTU read-back failed: {filename.name}')
    for i in range(mesh.GetCellData().GetNumberOfArrays()):
        expected = mesh.GetCellData().GetArray(i)
        actual = loaded.GetCellData().GetArray(expected.GetName())
        if actual is None or actual.GetNumberOfTuples() != expected.GetNumberOfTuples():
            raise OSError(f'VTU array read-back failed: {expected.GetName()}')
    return filename.stat().st_size


def _publish_directory(source: Path, destination: Path):
    """Atomic same-filesystem rename with *no replacement*, including races.

    Linux/macOS both provide exclusive rename APIs. If the OS/filesystem cannot
    guarantee this, fail closed instead of overwriting even an empty directory.
    """
    if sys.platform == 'win32':
        os.rename(source, destination)  # Windows fails if destination exists
        return
    libc = ctypes.CDLL(None, use_errno=True)
    a, b = os.fsencode(source), os.fsencode(destination)
    if sys.platform == 'darwin':
        fn = getattr(libc, 'renamex_np', None)
        if fn is None:
            raise OSError('Exclusive directory rename unavailable on this macOS.')
        fn.argtypes = [ctypes.c_char_p, ctypes.c_char_p, ctypes.c_uint]
        fn.restype = ctypes.c_int
        rc = fn(a, b, 0x00000004)  # RENAME_EXCL
    elif sys.platform.startswith('linux'):
        fn = getattr(libc, 'renameat2', None)
        if fn is None:
            raise OSError('Exclusive directory rename unavailable on this Linux.')
        fn.argtypes = [ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p, ctypes.c_uint]
        fn.restype = ctypes.c_int
        rc = fn(-100, a, -100, b, 1)  # AT_FDCWD, RENAME_NOREPLACE
    else:
        raise OSError('Exclusive directory publication is not supported on this platform.')
    if rc != 0:
        err = ctypes.get_errno()
        raise OSError(err, os.strerror(err), str(destination))


def _file_snapshot(*datasets):
    paths = set()
    for ds in datasets:
        if ds is None:
            continue
        identity = ds.metadata.vtk_source_identity
        if identity is not None:
            assert_unchanged(identity)
            paths.update(Path(item) for item in identity)
        else:
            paths.update(Path(item).absolute() for item in ds.metadata.source_files)
        verify = getattr(ds.heads, "assert_source_identity", None)
        if verify is not None:
            verify()
        head = getattr(ds.heads, 'path', None)
        if head is not None:
            paths.add(Path(head).resolve())
    def signature(path):
        st = path.stat()
        return st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns
    return {p: signature(p) for p in paths}


def _with_export_hdry(dataset, hdry):
    """Borrow readers unchanged; only the export-local metadata is overridden."""
    if dataset is None or hdry is None:
        return dataset
    from copy import copy
    view = copy(dataset)
    view.metadata = copy(dataset.metadata)
    view.metadata.hdry = hdry
    view.metadata.geometry_provenance = dict(dataset.metadata.geometry_provenance, hdry='user-confirmed export override')
    view.metadata.warnings = tuple(w for w in dataset.metadata.warnings if not w.startswith('HDRY unknown;'))
    return view


class VTKTimeSeriesExporter:
    """Borrow a live read-only dataset; caller owns its lifetime and reference.

    The GUI uses a modal dialog to prevent replacement/closure until the worker
    finishes. Existing binary readers serialize mapped reads with their locks.
    """
    def __init__(self, dataset, spec, *, baseline=None, mapping=None):
        self.dataset = dataset
        self.spec = spec
        self.baseline = baseline
        self.mapping = mapping

    def run(self, progress=None, cancel: Event | None = None):
        dataset = self.dataset
        spec = validate_export_spec(dataset, self.spec, baseline=self.baseline, mapping=self.mapping)
        dataset = _with_export_hdry(dataset, spec.hdry)
        axis = dataset.heads.time_axis
        if axis.unit != dataset.metadata.time_unit:
            raise ValueError('Head time axis and dataset time units disagree.')
        indices = resolve_export_times(axis, spec.times)
        reference_dataset = _with_export_hdry(self.baseline, spec.hdry) if 'drawdown' in spec.fields else None
        snapshot = _file_snapshot(dataset, reference_dataset)
        cancel = cancel if cancel is not None else Event()
        started = time.monotonic()
        completed, written, totim = 0, 0, None
        temporary = None
        published = False
        directory_identity = None

        def notify(stage):
            if progress is not None:
                progress(VTKExportProgress(stage, completed, len(indices), totim,
                                           time.monotonic()-started, written))

        try:
            with work_scope(cancel, notify):
                checkpoint('Preparing VTK export…')
                reference = None
                if reference_dataset is not None:
                    checkpoint('Validating and freezing drawdown reference…')
                    reference = capture_drawdown_reference(dataset, reference_dataset, self.mapping, indices)
                geometry = build_vtk_geometry(dataset, spec.layers)
                static = build_static_fields(dataset, geometry, reference)
                _set_cell_arrays(geometry.mesh, static)
                temporary = Path(tempfile.mkdtemp(prefix='.pv-vtk.partial-', dir=spec.destination.parent))
                st = temporary.stat()
                directory_identity = (st.st_dev, st.st_ino)
                frames_dir = temporary / 'frames'
                frames_dir.mkdir()
                entries = []
                array_types = {name: str(arr.dtype) for name, arr in static.items()}
                for seq, index in enumerate(indices):
                    totim = axis.by_index(index).totim
                    checkpoint(f'Reading saved TOTIM {totim:g}…')
                    frame = build_frame_fields(dataset, index, geometry, spec.fields, reference)
                    for name, arr in frame.items():
                        dtype = str(arr.dtype)
                        if name in array_types and array_types[name] != dtype:
                            raise ValueError(f'Unexpected dtype change for {name} across saved frames.')
                        array_types[name] = dtype
                    _set_cell_arrays(geometry.mesh, frame)
                    entry = collection_entry(axis, index, f'frames/model_{seq:06d}.vtu')
                    attach_frame_metadata(geometry.mesh, dataset, entry, reference)
                    if 'head' in spec.fields:
                        geometry.mesh.GetCellData().SetActiveScalars('head')
                    else:
                        geometry.mesh.GetCellData().SetActiveScalars('drawdown')
                    checkpoint(f'Writing VTU for TOTIM {totim:g}…')
                    written += write_vtu_frame(geometry.mesh, temporary / entry.file,
                                               encoding=spec.encoding, compression=spec.compression)
                    entries.append(entry)
                    completed += 1
                    checkpoint('Saved frame written')
                    del frame
                checkpoint('Checking source files and writing collection…')
                if _file_snapshot(dataset, reference_dataset) != snapshot:
                    raise ValueError('Model/reference files changed during export; no dataset published.')
                metadata = build_export_metadata(dataset, spec, geometry, reference, entries, array_types)
                write_json(metadata, temporary / 'metadata.json')
                summary = {'frame_count': completed, 'cell_count': len(geometry.cell_ids),
                           'vtu_bytes': written, 'elapsed_seconds_before_publication': time.monotonic()-started,
                           'first_totim': entries[0].totim, 'last_totim': entries[-1].totim}
                write_json(summary, temporary / 'export-summary.json')
                checkpoint()
                write_pvd(entries, temporary / 'model.pvd')
                written += sum((temporary / name).stat().st_size for name in ('metadata.json', 'export-summary.json', 'model.pvd'))
                checkpoint('Publishing completed VTK dataset…')
                # Final commit point. A cancellation arriving *after* this check
                # does not relabel an already completed export as cancelled.
                checkpoint()
                if _file_snapshot(dataset, reference_dataset) != snapshot:
                    raise ValueError('Model/reference files changed during export; no dataset published.')
                result = VTKExportResult(spec.destination, spec.destination/'model.pvd',
                    spec.destination/'metadata.json', completed, len(geometry.cell_ids), written,
                    time.monotonic()-started)
                try:
                    _publish_directory(temporary, spec.destination)
                    published = True
                    return result
                except KeyboardInterrupt:
                    # Recover only our own renamed directory, never a competing destination.
                    if temporary.exists() or not spec.destination.is_dir():
                        raise
                    st = spec.destination.stat()
                    if (st.st_dev, st.st_ino) != directory_identity:
                        raise
                    published = True
                    return result
        finally:
            if temporary is not None and not published:
                try:
                    if temporary.exists():
                        st = temporary.stat()
                        if (st.st_dev, st.st_ino) == directory_identity:
                            shutil.rmtree(temporary)
                except OSError as exc:
                    logging.getLogger(__name__).warning('Could not remove partial export %s: %s', temporary, exc)



def export_vtk_timeseries(dataset, spec, *, baseline=None, mapping=None, progress=None, cancel=None):
    return VTKTimeSeriesExporter(dataset, spec, baseline=baseline, mapping=mapping).run(progress, cancel)
