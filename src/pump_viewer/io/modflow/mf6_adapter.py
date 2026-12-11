"""Read-only single-model MODFLOW 6 GWF/DIS adapter (MF6-MVP-01)."""
from pathlib import Path
import math
from threading import RLock
import numpy as np
from pump_viewer.core import (StructuredGrid, GridTransform, BoundaryConditions,
                              ModelMetadata, ModelDataset, TimeUnit)
from pump_viewer.io.budget.service import period_times
from .detector import LegacyModflowError
from pump_viewer.analysis.work import checkpoint, Cancelled
from .head_reader import ModflowBinaryHeadSource


class MF6Error(LegacyModflowError):
    pass


def simulation_namefile(path):
    p = Path(path).expanduser().resolve()
    if p.is_dir():
        p = p / 'mfsim.nam'
    return p if p.name.lower() == 'mfsim.nam' else None


class MF6HeadSource(ModflowBinaryHeadSource):
    """The strict header index validates dimensions, completeness and offsets.

    Unlike generic sources, no full-frame reads are needed for validation.
    Raw double precision values remain untouched.
    """
    def __init__(self, *args, **kwargs):
        self._read_lock = RLock()
        super().__init__(*args, **kwargs)

    def _read_record(self, record):
        with self._read_lock:
            return super()._read_record(record)

    def close(self):
        with self._read_lock:
            super().close()

    def validate_index(self, shape):
        if self.shape != shape or self.index.incomplete_frames:
            raise MF6Error('HDS shape mismatch or incomplete saved frame')
        self.time_axis.validate()
        keys = [(p.kstp, p.kper) for p in self.time_axis.points]
        if len(set(keys)) != len(keys):
            raise MF6Error('Duplicate saved HDS step')


def _mfdata(package, name):
    """Resolve an instance MFData field, not a class-level template generator.

    FloPy 3.12 stores child-package file records (e.g. ATS) under a
    private instance name, while leaving the public template on the class.
    Fail closed on an unfamiliar API rather than silently ignoring a package.
    """
    for attr in (name, '_' + name):
        field = getattr(package, attr, None)
        getter = getattr(field, 'get_data', None)
        if callable(getter):
            return getter()
    raise MF6Error(f'FloPy data field unavailable: {type(package).__name__}.{name}')


def _reject_ats(tdis):
    rows = _mfdata(tdis, 'ats_filerecord')
    if rows is not None and len(rows):
        raise MF6Error('Adaptive time stepping (ATS) unsupported')


def _output(oc, name, directory, required):
    rows = _mfdata(oc, name)
    if rows is None or not len(rows):
        if required:
            raise MF6Error(f'OC: missing {name}')
        return None
    if len(rows) != 1:
        raise MF6Error(f'OC: multiple {name} outputs unsupported')
    value = rows[0][0]
    if value is None or not str(value).strip():
        raise MF6Error(f'OC: empty {name} filename')
    path = (directory / str(value)).resolve()
    if path.exists() and not path.is_file():
        raise MF6Error(f'OC: {name} is not a regular file: {path}')
    if required and not path.is_file():
        raise MF6Error(f'Saved heads missing: {path}; run mf6 first')
    return path


class MF6Adapter:
    def __init__(self, path):
        self.path = simulation_namefile(path)

    def load(self):
        if self.path is None or not self.path.is_file():
            raise MF6Error('Select an existing MF6 mfsim.nam')
        try:
            import flopy
        except ImportError as exc:
            raise MF6Error('MF6 requires flopy==3.12.0') from exc
        source = None
        from pump_viewer.core.source_identity import snapshot, assert_unchanged
        # Conservative inventory: all regular files under the simulation directory.
        # Files outside it are not certified by this inventory.
        from .legacy_adapter import _OPEN_CLOSE
        directory0 = self.path.parent
        files0 = [p for p in directory0.rglob("*") if p.is_file() and not p.is_symlink()]
        # External arrays can be outside the simulation directory. Inspect known
        # text package types before FloPy reads arrays, without decoding binaries.
        package_suffixes = {'.nam','.dis','.ic','.npf','.sto','.tdis','.oc','.chd','.wel','.drn','.ghb','.riv','.rch','.rcha','.evt','.evta','.obs','.hfb','.ims'}
        extra = set()
        for path in files0:
            if path.suffix.lower() not in package_suffixes:
                continue
            for line in path.read_text(errors='replace').splitlines():
                match = _OPEN_CLOSE.search(line.split('#',1)[0])
                if match:
                    raw = next(x for x in match.groups() if x is not None)
                    candidate = (path.parent / raw).resolve()
                    if candidate.is_file():
                        extra.add(candidate)
                    candidate = (directory0 / raw).resolve()
                    if candidate.is_file():
                        extra.add(candidate)
        original = snapshot([*files0, *extra])
        try:
            checkpoint("Loading MF6 input packages…")
            sim = flopy.mf6.MFSimulation.load(sim_ws=str(self.path.parent),
                                              verbosity_level=0, strict=True, lazy_io=True)
            checkpoint("Reading grid and time axis…")
            from .mf6_transport import select_models, inventory
            model, transport = select_models(sim)
            dis = model.get_package('DIS')
            if dis is None or dis.package_type.lower() != 'dis':
                raise MF6Error('Structured adapter requires DIS; use pump-viewer disv or Open MF6 DISV for DISV; DISU unsupported')
            # Reject advanced package semantics rather than reporting a misleading budget.
            allowed = {'dis', 'ic', 'npf', 'sto', 'oc', 'chd', 'wel', 'drn', 'ghb', 'riv', 'rch', 'rcha', 'evt', 'evta', 'obs', 'hfb', 'nam'}
            unsupported = sorted({p.package_type.lower() for p in model.packagelist} - allowed)
            if unsupported:
                raise MF6Error('Unsupported MF6 packages: ' + ', '.join(unsupported))
            tdis = sim.tdis
            _reject_ats(tdis)
            length = str(_mfdata(dis, 'length_units')).lower()
            if length not in ('meters', 'metres'):
                raise MF6Error('MVP requires DIS LENGTH_UNITS METERS (viewer labels are metric)')
            unit_name = str(_mfdata(tdis, 'time_units')).lower()
            try:
                unit = TimeUnit(unit_name)
            except ValueError as exc:
                raise MF6Error(f'Unsupported TDIS TIME_UNITS: {unit_name}') from exc
            periods = tuple((float(r[0]), int(r[1]), float(r[2])) for r in _mfdata(tdis, 'perioddata'))
            times, _ = period_times(periods)
            grid = StructuredGrid(int(_mfdata(dis, 'nlay')), int(_mfdata(dis, 'nrow')), int(_mfdata(dis, 'ncol')),
                                  dis.delr.array, dis.delc.array, dis.top.array, dis.botm.array)
            grid.validate()
            raw = dis.idomain.array
            domain = np.ones(grid.shape, dtype=np.int32) if raw is None else np.asarray(raw, dtype=np.int32)
            if domain.shape != grid.shape or np.any(domain < -1):
                raise MF6Error('Unsupported IDOMAIN values or shape')
            # IDOMAIN=-1 is a pass-through cell, NOT a constant head (IBOUND=-1).
            ibound = (domain > 0).astype(np.int32)
            mg = model.modelgrid
            from pump_viewer.io.gis.source import package_crs
            transform = GridTransform(grid, x_origin=float(mg.xoffset), y_origin=float(mg.yoffset), rotation_deg=float(mg.angrot), crs=package_crs(dis, mg))
            oc = model.get_package('OC')
            if oc is None:
                raise MF6Error('Missing OC package')
            directory = Path(model.model_ws).resolve()
            head = _output(oc, 'head_filerecord', directory, True)
            cbc = _output(oc, 'budget_filerecord', directory, False)
            checkpoint("Indexing saved heads…")
            source = MF6HeadSource(head, nlay=grid.nlay, nrow=grid.nrow, ncol=grid.ncol,
                                   time_unit=unit, strict=True)
            source.validate_index(grid.shape)
            for point in source.time_axis.points:
                key = (point.kstp, point.kper)
                if key not in times or not math.isclose(point.totim, times[key], rel_tol=1e-7, abs_tol=1e-7):
                    raise MF6Error(f'HDS time inconsistent with TDIS: {key}, TOTIM={point.totim}')
            files = [self.path, directory / model.name_file.filename]
            files.extend(directory / p.filename for p in model.packagelist)
            files.append(self.path.parent / tdis.filename)
            files.append(head)
            if cbc is not None and cbc.is_file():
                files.append(cbc)
            warnings = ['MF6 MVP: CHD cells remain active; no dynamic constant-head classification.',
                        'MF6 budgets contain saved CBC terms only; completeness not verified against listing. Original budget panel is domain-only; use Zone Budget for saved zonal rates. No particle tracking.']
            if cbc is None or not cbc.is_file():
                warnings.append('No saved OC budget file; heads remain available.')
            ic = model.get_package('IC')
            sto = model.get_package('STO')
            steady_periods = []
            if sto is None:
                steady_periods = list(range(len(periods)))
            else:
                # Explicit period markers persist across later periods. If neither
                # marker is available, do not claim a steady period.
                def markers(name):
                    field = getattr(sto, name, None)
                    getter = getattr(field, 'get_data', None)
                    if not callable(getter):
                        return None
                    try:
                        data = getter()
                    except Exception:
                        return None
                    if data is None:
                        return set()
                    if not isinstance(data, dict):
                        return None
                    return {int(k) for k, v in data.items()
                            if v is not None and np.asarray(v).size == 1
                            and bool(np.asarray(v).item())}
                ss, tr = markers('steady_state'), markers('transient')
                if ss is not None and tr is not None:
                    flag = False
                    for period in range(len(periods)):
                        if period in ss: flag = True
                        if period in tr: flag = False
                        if flag: steady_periods.append(period)
            metadata = ModelMetadata(name=model.name, source_format='mf6', length_unit='metres (MF6 DIS)',
                time_unit=unit, source_files=tuple(str(p) for p in dict.fromkeys(files)),
                warnings=tuple(warnings), adapter_version='mf6-mvp/0.1', hdry=-1e30, hnoflo=1e30,
                budget_periods=periods, geometry_provenance={'heads': str(head), 'mf6_cbc': str(cbc) if cbc else '',
                'idomain': 'IDOMAIN > 0 active; 0 and -1 masked', 'starting_heads': 'IC STRT is not a natural baseline'},
                starting_heads=None if ic is None else np.asarray(ic.strt.array),
                steady_periods=tuple(steady_periods), idomain=domain.copy(),
                vtk_source_identity={k:v for k,v in original.items() if cbc is None or Path(k).resolve()!=cbc},
                vtk_dependencies_complete=False)
            dataset = ModelDataset(grid, transform, BoundaryConditions(ibound), source, metadata)
            dataset.validate()
            if transport is not None:
                try:
                    metadata.gwt_inventory = inventory(transport, dataset, times)
                except (MF6Error, ValueError, OSError) as exc:
                    metadata.warnings += (f'GWT unavailable: {exc}',)
            assert_unchanged(metadata.vtk_source_identity)
            source.assert_source_identity()
            checkpoint("Model ready")
            return dataset
        except BaseException as exc:
            if source is not None:
                source.close()
            if not isinstance(exc, Exception) or isinstance(exc, (MF6Error, Cancelled)):
                raise
            raise MF6Error(f'{self.path}: {exc}') from exc
