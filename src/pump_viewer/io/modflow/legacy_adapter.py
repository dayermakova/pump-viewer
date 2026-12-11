"""Read-only loader for structured MODFLOW-2005 and MODFLOW-NWT projects."""
from __future__ import annotations
import re
from pathlib import Path
import numpy as np
from .detector import ModelFormatDetector, LegacyModflowError
from .flopy_converter import FloPyDatasetConverter, _TIME
from .head_reader import ModflowBinaryHeadSource

_OPEN_CLOSE = re.compile(r'(?i)\bOPEN/CLOSE\s+(?:"([^"]+)"|\'([^\']+)\'|(\S+))')
_EXTERNAL = re.compile(r'(?i)^\s*EXTERNAL\s+(\d+)\b')


def _check_inputs(info):
    directory = info.path.parent
    paths = [info.path]
    missing = []
    unit_files = {}
    for entry in info.entries:
        p = (directory / entry.filename).resolve()
        if entry.kind in {'DATA', 'DATA(BINARY)'}:
            unit_files[entry.unit] = p
        if entry.kind in {'LIST', 'DATA(BINARY)'}:
            # Output datasets may be absent (CBC/DDN); only HDS is mandatory.
            if p.is_file():
                paths.append(p)
            continue
        if not p.is_file():
            missing.append(str(p))
        else:
            paths.append(p)
    if missing:
        raise LegacyModflowError(f'{info.path}: missing input files: {", ".join(missing)}')
    # Classic array directives are resolved against the NAM directory.
    # Inspect only declared text input, never binary data or output listings.
    for entry in info.entries:
        if entry.kind in {'LIST', 'DATA(BINARY)', 'DATA'}:
            continue
        file = directory / entry.filename
        try:
            lines = file.read_text(errors='replace').splitlines()
        except OSError as exc:
            raise LegacyModflowError(f'{file}: could not read package {entry.kind}: {exc}') from exc
        for number, line in enumerate(lines, 1):
            line = line.split('#', 1)[0]
            match = _OPEN_CLOSE.search(line)
            if match:
                raw = next(s for s in match.groups() if s is not None)
                ext = (directory / raw).resolve()
                if not ext.is_file():
                    missing.append(f'{ext} ({file}:{number} OPEN/CLOSE)')
                elif ext not in paths:
                    paths.append(ext)
            match = _EXTERNAL.match(line)
            if match:
                unit = int(match.group(1))
                if unit not in unit_files:
                    missing.append(f'{file}:{number}: EXTERNAL unit {unit} not declared in NAM')
                elif not unit_files[unit].is_file():
                    missing.append(str(unit_files[unit]))
    if missing:
        raise LegacyModflowError(f'{info.path}: missing external files/references: {", ".join(missing)}')
    return paths


def _head_path(info, model):
    # OC's IUHEAD is authoritative. Do not confuse budget outputs with heads.
    oc = model.get_package('OC')
    if oc is None:
        raise LegacyModflowError(f'{info.path}: OC package not loaded')
    unit = int(getattr(oc, 'iuhead', 0) or 0)
    if unit <= 0:
        raise LegacyModflowError(f'{info.path}: OC does not specify binary head unit IUHEAD')
    matching = [e for e in info.entries if e.unit == unit and e.kind == 'DATA(BINARY)']
    if len(matching) != 1:
        raise LegacyModflowError(f'{info.path}: OC IUHEAD={unit}: missing DATA(BINARY) with this unit in NAM')
    p = (info.path.parent / matching[0].filename).resolve()
    if not p.is_file():
        raise LegacyModflowError(f'{info.path}: missing HDS: {p}; solver is not run')
    return p


class LegacyModflowAdapter:
    def __init__(self, nam_path: str | Path):
        self.nam_path = nam_path

    def load(self):
        info = ModelFormatDetector().detect(self.nam_path)
        if info.variant == 'pmwin':
            raise LegacyModflowError(f'{info.path}: PMWIN project without DIS; use --pmwin <directory>')
        files = _check_inputs(info)
        from pump_viewer.core.source_identity import snapshot, assert_unchanged
        optional_outputs = {(info.path.parent/e.filename).resolve() for e in info.entries
                            if e.kind == 'LIST' or (e.kind == 'DATA(BINARY)' and Path(e.filename).suffix.lower() in ('.cbc','.bud','.cbb','.ddn'))}
        original = snapshot(p for p in files if p not in optional_outputs)
        try:
            import flopy
        except ImportError as exc:
            raise LegacyModflowError('Reading MF2005/NWT requires flopy>=3.12.0') from exc
        try:
            model = flopy.modflow.Modflow.load(info.path.name, model_ws=str(info.path.parent),
                                               version=info.variant, check=False, forgive=False,
                                               verbose=False)
        except Exception as exc:
            raise LegacyModflowError(f'{info.path}: FloPy loading error ({info.variant}): {exc}') from exc
        if model is None:
            raise LegacyModflowError(f'{info.path}: FloPy could not load model or required package')
        for name in ('DIS', 'BAS6', 'OC', 'NWT' if info.variant == 'mfnwt' else 'DIS'):
            if model.get_package(name) is None:
                raise LegacyModflowError(f'{info.path}: FloPy skipped required package {name}')
        dis = model.get_package('DIS')
        if np.any(np.asarray(dis.laycbd.array)):
            raise LegacyModflowError(f'{info.path}: DIS LAYCBD ≠ 0: quasi-3D confining beds unsupported')
        head_path = _head_path(info, model)
        timeunit = _TIME.get(int(dis.itmuni))
        if timeunit is None:
            raise LegacyModflowError(f'{info.path}: DIS ITMUNI={dis.itmuni} unsupported')
        try:
            source = ModflowBinaryHeadSource(head_path, nlay=int(dis.nlay),
                                             nrow=int(dis.nrow), ncol=int(dis.ncol),
                                             time_unit=timeunit, expected_text='HEAD', strict=True)
        except Exception as exc:
            raise LegacyModflowError(f'{head_path}: corrupt, incomplete or unsupported HDS: {exc}') from exc
        try:
            if source.index.incomplete_frames:
                raise LegacyModflowError(f'{head_path}: HDS contains incomplete frames')
            nstp = np.asarray(dis.nstp.array).reshape(-1)
            for point in source.time_axis.points:
                if point.kper >= len(nstp) or point.kstp >= int(nstp[point.kper]):
                    raise LegacyModflowError(f'{head_path}: KPER/KSTP outside DIS range: {point.kper}/{point.kstp}')
            if source.time_axis.points[-1].totim > sum(np.asarray(dis.perlen.array).ravel()) + 1e-5:
                raise LegacyModflowError(f'{head_path}: TOTIM outside DIS bounds')
            files.append(head_path)
            dataset = FloPyDatasetConverter().convert(model, info, source, list(dict.fromkeys(files)))
            if str(head_path.absolute()) not in original:
                original.update(snapshot((head_path,)))
            assert_unchanged(original)
            source.assert_source_identity()
            dataset.metadata.vtk_source_identity = original
            dataset.metadata.vtk_dependencies_complete = False  # classic external directives may be nested
            return dataset
        except BaseException:
            source.close()
            raise


def load_modflow_project(path: str | Path):
    from .mf6_adapter import MF6Adapter, simulation_namefile
    if simulation_namefile(path) is not None and simulation_namefile(path).is_file():
        return MF6Adapter(path).load()
    return LegacyModflowAdapter(path).load()
