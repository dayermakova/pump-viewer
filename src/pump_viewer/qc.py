"""Shared quality-mask semantics (V1 stage 9.3.4).

One classification used by map, 3D, section, Selected cell, the scale scan and CSV:
valid · dry · inactive · missing · suspect (+ zero for effective porosity, constant for
fixed-value transport cells). Values are never changed, clipped or smoothed here.
"""
from __future__ import annotations
from types import SimpleNamespace
import numpy as np

from pump_viewer.analysis.masks import HeadValidity

# Colours match the section legend (Dry / Inactive / Missing / Suspect) + Zero / Constant.
COLORS = dict(dry='#e6c8a4', inactive='#aeb7c2', missing='#d9dde2', suspect='#d9a1b4', zero='#3f3f46',
              constant='#b91c1c')
LABELS = dict(zero='Zero', suspect='Suspect', missing='Missing', inactive='Inactive', dry='Dry',
              constant='Constant concentration (ICBUND < 0)')


def quantity(pump):
    return getattr(pump.metadata, 'quantity', None) or 'head'


def field_validity(pump, frame):
    """Masks for one full (nlay, nrow, ncol) frame of `pump`'s displayed quantity."""
    ib = np.asarray(pump.boundaries.ibound)
    if quantity(pump) == 'porosity':
        frame = np.asarray(np.ma.getdata(frame), dtype=float)
        from pump_viewer.io.pmwin.porosity import classify_porosity
        m = classify_porosity(frame, ib)
        none = np.zeros(frame.shape, bool)
        return SimpleNamespace(valid=m['valid'], dry=none, inactive=~m['active'], missing=m['missing'],
                               suspect=m['suspect'], zero=m['zero'], constant=none)
    hv = HeadValidity.classify(frame, ib, hdry=pump.metadata.hdry, hnoflo=pump.metadata.hnoflo,
                               screen_extreme_heads=quantity(pump) == 'head')
    constant = (ib < 0) if quantity(pump) == 'concentration' else np.zeros(np.shape(frame), bool)
    none = np.zeros(np.shape(frame), bool)
    return SimpleNamespace(valid=hv.valid, dry=hv.dry, inactive=hv.inactive,
                           missing=(hv.missing | hv.nonfinite) & ~hv.inactive & ~hv.dry,
                           suspect=none, zero=none, constant=constant)


def overlay_categories(pump, masks):
    """Categories drawn as explicit colour overlays (not on the value scale)."""
    q = quantity(pump)
    if q == 'porosity':
        return ('zero', 'suspect', 'missing')
    if q == 'concentration':
        return ('constant',)
    return ()


def legend_html(cats):
    if not cats:
        return ''
    parts = [f"<span style='color:{COLORS[c]}'>■</span> {LABELS[c] if c != 'constant' else 'constant conc. (outline)'}"
             for c in cats]
    return ' | QC: ' + ', '.join(parts) + (' — excluded from the scale' if 'constant' not in cats else '')
