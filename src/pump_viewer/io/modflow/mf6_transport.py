"""Read-only GWT concentrations on the matching GWF structured grid."""
from pathlib import Path
import math
import numpy as np
from .mf6_adapter import MF6Error, MF6HeadSource, _mfdata, _output
from pump_viewer.io.mt3dms.model import (TransportComponent, TransportInventory,
    InventoryEntry, IcbundMask, TransportFileError)


def select_models(sim):
    models = [sim.get_model(n) for n in sim.model_names]
    flow = [m for m in models if str(m.model_type).lower() in ('gwf', 'gwf6')]
    transport = [m for m in models if str(m.model_type).lower() in ('gwt', 'gwt6')]
    if len(flow) != 1 or len(transport) > 1 or len(models) != len(flow)+len(transport):
        raise MF6Error('Supported: one GWF, optionally one coupled GWT')
    if transport:
        exchanges = _mfdata(sim.name_file, 'exchanges')
        expected = (flow[0].name.lower(), transport[0].name.lower())
        if exchanges is None or len(exchanges) != 1 or tuple(str(exchanges[0][i]).lower() for i in (2, 3)) != expected or str(exchanges[0][0]).upper() != 'GWF6-GWT6':
            raise MF6Error('Expected exactly one GWF6-GWT6 exchange')
    return flow[0], transport[0] if transport else None


def concentration_source(component, pump):
    g = pump.grid
    src = None
    try:
        src = MF6HeadSource(component.path, nlay=g.nlay, nrow=g.nrow, ncol=g.ncol,
                            expected_text='CONCENTRATION', time_unit=pump.metadata.time_unit)
        src.validate_index(g.shape)
        times = component.metadata['tdis_times']
        for p in src.time_axis.points:
            key = (p.kstp, p.kper)
            if key not in times or not math.isclose(p.totim, times[key], rel_tol=1e-7, abs_tol=1e-7):
                raise MF6Error(f'GWT concentration time inconsistent with TDIS: {key}')
        return src
    except Exception as exc:
        if src is not None:
            src.close()
        raise TransportFileError(str(exc)) from exc


def inventory(model, pump, times):
    """Only expose concentrations when geometry, mask and saved output agree."""
    dis = model.get_package('DIS')
    if dis is None or dis.package_type.lower() != 'dis':
        raise MF6Error('GWT requires structured DIS')
    g = pump.grid
    for name in ('nlay', 'nrow', 'ncol'):
        if int(_mfdata(dis, name)) != getattr(g, name):
            raise MF6Error(f'GWT grid mismatch: {name}')
    for name in ('delr', 'delc', 'top', 'botm'):
        if not np.array_equal(np.asarray(getattr(dis, name).array), getattr(g, name)):
            raise MF6Error(f'GWT grid mismatch: {name}')
    mg = model.modelgrid
    for actual, expected in ((mg.xoffset, pump.transform.x_origin), (mg.yoffset, pump.transform.y_origin), (mg.angrot, pump.transform.rotation_deg)):
        if not math.isclose(float(actual), expected, rel_tol=0, abs_tol=1e-9):
            raise MF6Error('GWT grid transform mismatch')
    raw = dis.idomain.array
    domain = np.ones(g.shape, dtype=int) if raw is None else np.asarray(raw)
    if domain.shape != g.shape or not np.isin(domain, [-1, 0, 1]).all() or not np.array_equal(domain > 0, pump.boundaries.ibound > 0):
        raise MF6Error('GWT active domain mismatch')
    mask = IcbundMask((domain > 0).astype(int), str(Path(model.model_ws)/dis.filename), 'ok')
    oc = model.get_package('OC')
    if oc is None:
        raise MF6Error('GWT missing OC')
    path = _output(oc, 'concentration_filerecord', Path(model.model_ws), False)
    if path is None or not path.is_file():
        raise MF6Error('GWT saved concentration output missing; check OC and run mf6')
    comp = TransportComponent(model.name, f'{model.name} (MF6 GWT)', str(path),
        units='model units (mass/volume)', mask=mask, cinact=1e30,
        metadata={'format': 'mf6-gwt', 'tdis_times': times})
    with concentration_source(comp, pump) as src:
        comp.metadata['records'] = len(src.time_axis)
    return TransportInventory(str(path.parent), [InventoryEntry(str(path), path.stat().st_size,
        'MF6 GWT concentration', 'saved concentrations', 'indexed')], [comp], mask, [])
