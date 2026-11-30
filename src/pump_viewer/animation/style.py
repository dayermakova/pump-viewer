"""Shared visual style contract for particles / pathlines / 3D block (V1 stage 9.4).

Used by BOTH the interactive window and the off-screen exporter, so the GUI and the
exported video cannot drift apart. Pure Python + NumPy (no Qt/VTK).

Thinning is a DISPLAY operation only: the calculated pathlines are never modified,
reordered or dropped from the analysis; only the set of drawn reference lines changes.
"""
from __future__ import annotations
from dataclasses import dataclass
import numpy as np

SCIENTIFIC = 'scientific'
PRESENTATION = 'presentation'
FIELD = 'field'            # 3D colour: quantitative field (viridis, numeric bar)
GEOMETRY = 'geometry'      # 3D colour: neutral colour per layer NUMBER (not lithology)

# Seed-layer colours, kept out of the viridis range used by the quantitative legend.
LAYER_COLORS = ('#22d3ee', '#a78bfa', '#f59e0b', '#f472b6', '#84cc16', '#fb7185', '#38bdf8', '#facc15')
# Neutral greys/blues for "Layer geometry": layer number only.
# RC-06: muted, hue-separated neutrals with alternating lightness (adjacent layers differ in hue AND
# lightness). Colour = layer number only; no lithology or other geological meaning is implied.
GEOMETRY_COLORS = ('#93aac4', '#cdbfa6', '#6f8f86', '#b8a3b8', '#56708c', '#d6d2c4', '#8a9a6e', '#cdb3ab')


@dataclass(frozen=True)
class ParticleStyle:
    name: str
    max_lines: int | None        # displayed reference lines (None = all calculated)
    line_width: float            # px
    line_opacity: float
    particle_count: int
    particle_px_1080: float      # point diameter at 1080p
    trail_seconds: float
    trail_opacity: float         # opacity of the newest trail sample (fades to 0)
    observations: bool


STYLES = {
    SCIENTIFIC: ParticleStyle(SCIENTIFIC, None, 1.0, 0.30, 100, 4.0, 0.6, 0.85, True),
    PRESENTATION: ParticleStyle(PRESENTATION, 32, 1.0, 0.15, 100, 6.0, 0.4, 0.9, False),
}


def layer_color(k):
    return LAYER_COLORS[int(k) % len(LAYER_COLORS)]


def geometry_color(k):
    return GEOMETRY_COLORS[int(k) % len(GEOMETRY_COLORS)]


def hex_rgb(color):
    c = color.lstrip('#')
    return np.array([int(c[i:i + 2], 16) for i in (0, 2, 4)], dtype=np.uint8)


def seed_layer(path):
    """0-based seed layer of a stage-J path (seed cell (k, i, j)); falls back to the first cell."""
    seed = getattr(path, 'seed', None)
    cell = getattr(seed, 'cell', None)
    if cell is None:
        cells = getattr(path, 'cells', None) or ((0,),)
        cell = cells[0]
    return int(cell[0])


def filter_layers(paths, layers=None):
    """Indices of paths whose seed layer is in `layers` (None = all)."""
    if layers is None:
        return list(range(len(paths)))
    wanted = {int(k) for k in layers}
    return [n for n, p in enumerate(paths) if seed_layer(p) in wanted]


def select_pathlines(paths, max_lines=None, layers=None):
    """Deterministic, representative subset of path INDICES for display.

    * every requested seed layer keeps a share proportional to its path count (≥ 1 each);
    * inside a layer, paths are ordered by the bearing of their seed around the layer's seed
      centroid (then by distance) and picked at evenly spaced ranks, so the subset follows the
      spatial distribution instead of the first records of the array;
    * same input -> same output; the input sequence is never modified.
    """
    idx = filter_layers(paths, layers)
    if max_lines is None or len(idx) <= max_lines:
        return idx
    groups = {}
    for n in idx:
        groups.setdefault(seed_layer(paths[n]), []).append(n)
    keys = sorted(groups)
    total = len(idx)
    quota = {k: max(1, int(round(max_lines * len(groups[k]) / total))) for k in keys}
    while sum(quota.values()) > max_lines and any(q > 1 for q in quota.values()):
        k = max(keys, key=lambda k: (quota[k], -keys.index(k)))
        quota[k] -= 1
    while sum(quota.values()) < max_lines:
        k = max(keys, key=lambda k: (len(groups[k]) - quota[k], -keys.index(k)))
        if quota[k] >= len(groups[k]):
            break
        quota[k] += 1
    chosen = []
    for k in keys:
        members = groups[k]
        start = np.array([np.asarray(paths[n].points, float)[0, :2] for n in members])
        c = start.mean(axis=0)
        ang = np.arctan2(start[:, 1] - c[1], start[:, 0] - c[0])
        dist = np.hypot(start[:, 0] - c[0], start[:, 1] - c[1])
        order = [members[m] for m in np.lexsort((np.asarray(members), dist, ang))]
        q = min(quota[k], len(order))
        ranks = np.floor((np.arange(q) + 0.5) * len(order) / q).astype(int)
        chosen.extend(order[r] for r in ranks)
    return sorted(chosen)


def trail_rgba(age, colors, opacity):
    """Per-vertex RGBA for fading trails: age 0 = oldest (transparent) .. 1 = newest."""
    a = np.clip(np.asarray(age, float), 0, 1)
    rgba = np.empty((len(a), 4), dtype=np.uint8)
    rgba[:, :3] = colors
    rgba[:, 3] = np.round(255 * opacity * a ** 1.5).astype(np.uint8)
    return rgba


def pathline_counts(raw_paths, layers=None):
    """RC-03: seeds in the selected seed layers, drawable lines among them (>= 2 points) and all
    calculated pathlines. A seed without a drawable line is not a tracing error (e.g. it starts in
    a sink cell); the label explains the difference instead of hiding it."""
    raw = list(raw_paths)
    sel = filter_layers(raw, layers)
    drawable = sum(1 for n in sel if len(raw[n].points) > 1)
    return dict(calculated=len(raw), seeds=len(sel), drawable=drawable)


def pathline_label_compact(shown, drawable, seeds, layers=None, calculated=None):
    """Short RC-03 form for the export legend row (fits the 1080p/720p template)."""
    lay = '+'.join(f'L{int(k) + 1}' for k in sorted(layers)) if layers else 'all layers'
    text = f'Lines: {shown} shown / {drawable} drawable / {seeds} seeds ({lay})'
    if calculated is not None and calculated != seeds:
        text += f' / {calculated} calculated'
    return text


def pathline_label(shown, total, seeds=None, layers=None, calculated=None):
    """'Showing <shown> of <drawable> ...'. With `seeds` the label distinguishes seeds of the selected
    layers, drawable lines and displayed lines (RC-03); the 2-argument form is the stage 9.4 text."""
    if seeds is None:
        return f'Showing {shown} of {total} calculated pathlines'
    lay = '+'.join(f'L{int(k) + 1}' for k in sorted(layers)) if layers else 'all layers'
    text = f'Showing {shown} of {total} drawable pathlines · {seeds} seeds ({lay})'
    if seeds > total:
        text += f', {seeds - total} without a drawable line'
    if calculated is not None and calculated != seeds:
        text += f' · {calculated} calculated in total'
    return text
