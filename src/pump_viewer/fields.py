"""Unified Data-mode contract (V1 stage 9.2, MT-01).

`FieldSource` describes one displayable physical quantity of a project: whether it
is available (and why not), its layers, time axis, units, quality-mask categories,
colour-scale strategy, data sources and permitted views. It reuses the existing
adapters/inventories; nothing is re-read or recomputed here. No Qt / VTK.
"""
from __future__ import annotations
from dataclasses import dataclass, field
from pathlib import Path

MODES = ('head', 'drawdown', 'concentration', 'compaction', 'subsidence', 'porosity')
LABELS = {'head': 'Head', 'drawdown': 'Drawdown (Δh)', 'concentration': 'Concentration',
          'compaction': 'Compaction', 'subsidence': 'Subsidence', 'porosity': 'Effective porosity'}
# Quality-mask semantics shared by map, 3D, section, Selected cell and CSV (9.3.4).
MASKS = ('valid', 'dry', 'inactive', 'missing', 'suspect')


@dataclass(frozen=True)
class FieldSource:
    mode: str
    label: str
    available: bool
    reason: str = ''
    units: str = ''
    time_axis: str = 'head'            # head | ucn | own | static
    n_times: int = 0
    layers: str = 'model'              # model | surface | present
    layers_present: tuple = ()
    views: tuple = ('map', '3d', 'section')
    playback: bool = True
    time_series: bool = True
    masks: tuple = ('valid', 'inactive')
    scale: str = ''
    sources: tuple = ()
    components: tuple = ()
    notes: tuple = field(default_factory=tuple)

    @property
    def tooltip(self):
        if not self.available:
            return self.reason
        bits = [f'{self.label}: {self.units}' if self.units else self.label,
                {'head': 'Head TOTIM axis', 'ucn': 'own UCN TOTIM axis (not mapped to Head TOTIM)',
                 'own': 'own saved-step axis (not mapped to Head TOTIM)',
                 'static': 'static parameter (no time axis)'}[self.time_axis]]
        if self.layers == 'surface':
            bits.append('land-surface field (no layer selection)')
        return ' · '.join(bits + list(self.notes))


def _names(files):
    return tuple(str(f) for f in files if f)


def describe_fields(pump, baseline=None, transport_inventory=None, deformation_inventory=None,
                    baseline_path=None):
    """{mode: FieldSource} for the flow project `pump` (a ModelDataset)."""
    md = pump.metadata
    n = len(pump.heads.time_axis)
    length = str(getattr(md, 'length_unit', 'm') or 'm')
    flow_src = _names(md.source_files)
    out = {}
    out['head'] = FieldSource('head', LABELS['head'], True, units=length, n_times=n,
                              masks=('valid', 'dry', 'inactive'), scale='layer range over all saved times',
                              sources=flow_src)
    bl_src = _names([baseline_path]) if baseline_path else (('baseline (in memory)',) if baseline is not None else ())
    out['drawdown'] = FieldSource(
        'drawdown', LABELS['drawdown'], baseline is not None,
        reason='' if baseline is not None else 'Choose a drawdown reference (Analysis → Drawdown reference or --baseline); none loaded',
        units=length, n_times=n, masks=('valid', 'dry', 'inactive', 'missing'),
        scale='Δh = baseline − head; layer range over all saved times', sources=flow_src + bl_src)
    inv = transport_inventory
    if inv is not None and getattr(inv, 'found', False):
        comps = tuple(c.id for c in inv.components)
        units = sorted({str(c.units) for c in inv.components})
        files = _names(getattr(c, 'path', None) or getattr(c, 'source', None) for c in inv.components)
        known = all(c.mask is not None and c.mask.known for c in inv.components)
        out['concentration'] = FieldSource(
            'concentration', LABELS['concentration'], True, units=', '.join(units), time_axis='ucn',
            masks=('valid', 'inactive', 'missing') + (() if known else ('suspect',)),
            scale='per component: range over all transport steps', sources=files, components=comps,
            notes=(('IDOMAIN active mask',) if known and all(c.metadata.get('format') == 'mf6-gwt' for c in inv.components) else ('ICBUND mask from BTN',) if known else ('transport mask unknown (no ICBUND)',)))
    else:
        from pump_viewer.io.mt3dms import RESULTS_NOT_FOUND
        out['concentration'] = FieldSource('concentration', LABELS['concentration'], False,
                                           reason=(inv.summary() if inv is not None else RESULTS_NOT_FOUND),
                                           time_axis='ucn')
    dinv = deformation_inventory
    for kind in ('compaction', 'subsidence'):
        res = getattr(dinv, kind, None) if dinv is not None else None
        if res is None:
            from pump_viewer.io.deformation import COMPACTION_NOT_FOUND, SUBSIDENCE_NOT_FOUND
            missing = COMPACTION_NOT_FOUND if kind == 'compaction' else SUBSIDENCE_NOT_FOUND
            out[kind] = FieldSource(kind, LABELS[kind], False,
                                    reason=dinv.message(kind) if dinv is not None else missing, time_axis='own')
            continue
        surface = kind == 'subsidence'
        out[kind] = FieldSource(
            kind, LABELS[kind], True, units=str(res.source_units), time_axis='own', n_times=len(res.records),
            layers='surface' if surface else 'present',
            layers_present=() if surface else tuple(getattr(res, 'layers_present', ())),
            views=('map', '3d') if surface else ('map', '3d', 'section'),
            masks=('valid', 'missing'), scale='range over all saved steps', sources=_names([res.path]),
            notes=('sign / accumulation as stored (not confirmed)',))
    por = getattr(md, 'effective_porosity', None)
    out['porosity'] = FieldSource(
        'porosity', LABELS['porosity'], por is not None,
        reason='' if por is not None else (getattr(md, 'porosity_source', None) or 'No effective-porosity file found'),
        units='dimensionless', time_axis='static', n_times=0, playback=False, time_series=False,
        masks=('valid', 'inactive', 'missing', 'suspect', 'zero'), scale='valid cells only (Zero/Suspect/Missing excluded)',
        sources=(str(md.porosity_source),) if por is not None and md.porosity_source else ())
    return out


def same_geometry(pump_a, pump_b):
    """Camera / VE may be carried over only between views of the same grid."""
    try:
        return tuple(pump_a.grid.shape) == tuple(pump_b.grid.shape) and \
            abs(float(pump_a.transform.rotation_deg) - float(pump_b.transform.rotation_deg)) < 1e-9
    except AttributeError:
        return False


def project_label(path):
    return Path(path).name if path else ''
