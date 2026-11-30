"""PMWIN 7 observation files (``<model>.<kind>_observation``).

Layout confirmed on mm4 (all four files, 225 782 bytes, byte-identical):

* header, 62 bytes: ASCII ``PMWIN7000_OBSERVATION_FILE`` (26 bytes), int32
  number of point records at offset 26; the remaining header bytes are kept
  raw in ``metadata['header_hex']`` (meaning not confirmed).
* point record, 1254 bytes: name (12 bytes, latin-1, space padded); int16 at
  12 (always -1 on mm4, meaning unconfirmed); float32 X, Y at 14, 18 (PMWIN
  world metres, same frame as the ``.grd`` origin); float32 layer
  proportions from offset 22, one per model layer; RGB display colour at
  1230..1232. Bytes after the layer proportions up to 1230 are the
  observation-value area: on mm4 they are all zero. Non-zero bytes there are
  NOT decoded (format unconfirmed); a warning is issued and ``observed``
  stays empty rather than guessed.

Coordinates: local x = X - x_left, local y = Y - (y_top - total height),
where x_left / y_top come from the second line of ``<model>.grd``.
PMWIN indices are converted explicitly: row 0 = north, column 0 = west.
"""
from __future__ import annotations
from pathlib import Path
import struct
import numpy as np
from .model import ObservationPoint, ObservationFile, ObservationFormatError, OBSERVATION_KINDS, UNITS

MAGIC = b'PMWIN7000_OBSERVATION_FILE'
HEADER = 62
RECORD = 1254
COLOUR_AT = 1230
# file-name suffixes written by PMWIN 7 for each kind
SUFFIXES = {'head': ('head',), 'drawdown': ('drawdown', 'ddown'), 'concentration': ('conc', 'concentration'),
            'compaction': ('compaction',), 'subsidence': ('subsidence',)}


def read_pmwin_grid_origin(grd_path):
    """Return (x_left, y_top, rotation_deg) from a PMWIN ``.grd`` text header, or None."""
    try:
        with open(grd_path, 'rb') as fh:
            lines = fh.read(512).decode('latin-1').splitlines()
        vals = [float(v) for v in lines[1].split()]
        if len(vals) < 2:
            return None
        return vals[0], vals[1], (vals[2] if len(vals) > 2 else 0.0)
    except (OSError, IndexError, ValueError):
        return None


def _cell_index(edges, value):
    """Index of the cell containing ``value`` along increasing ``edges``; None outside."""
    if not (edges[0] <= value <= edges[-1]):
        return None
    i = int(np.searchsorted(edges, value, side='right') - 1)
    return min(i, len(edges) - 2)


def read_pmwin_observation_file(path, kind, grid, origin):
    """Parse one PMWIN observation file into an :class:`ObservationFile`.

    ``grid`` is the Pump Viewer StructuredGrid, ``origin`` the (x_left, y_top,
    rotation) tuple from :func:`read_pmwin_grid_origin` or None.
    Raises :class:`ObservationFormatError` for a corrupt / foreign file.
    """
    if kind not in OBSERVATION_KINDS:
        raise ValueError(f'unknown observation kind {kind!r}')
    path = Path(path)
    data = path.read_bytes()
    size = len(data)
    if size == 0:
        return ObservationFile(kind, str(path), 'empty', (), 0, 0, ('file is empty (0 bytes)',))
    if not data.startswith(MAGIC):
        raise ObservationFormatError(f'{path.name}: not a PMWIN7000 observation file (magic missing)')
    if size < HEADER:
        raise ObservationFormatError(f'{path.name}: truncated header ({size} bytes)')
    count = struct.unpack_from('<i', data, 26)[0]
    if count < 0 or size != HEADER + count * RECORD:
        raise ObservationFormatError(
            f'{path.name}: size {size} does not match {count} records of {RECORD} bytes')
    meta = {'header_hex': data[26:HEADER].hex(), 'record_bytes': RECORD, 'format': 'PMWIN7000 observation'}
    if count == 0:
        return ObservationFile(kind, str(path), 'empty', (), size, 0, ('no point records',), meta)
    warnings = []
    nlay = grid.nlay
    xe = np.concatenate([[0.0], np.cumsum(np.asarray(grid.delr, float))])
    yn = np.concatenate([[0.0], np.cumsum(np.asarray(grid.delc, float))])   # distance from north edge
    height = float(yn[-1])
    if origin is None:
        warnings.append('grid origin (.grd) unavailable: points not located in the grid')
    elif abs(float(origin[2])) > 1e-9:
        warnings.append('rotated PMWIN grid: not supported, points not located')
        origin = None
    points = []
    undecoded = 0
    for i in range(count):
        rec = data[HEADER + i * RECORD: HEADER + (i + 1) * RECORD]
        name = rec[:12].decode('latin-1').strip() or str(i + 1)
        flag = struct.unpack_from('<h', rec, 12)[0]
        X, Y = struct.unpack_from('<2f', rec, 14)
        props = np.frombuffer(rec, dtype='<f4', count=nlay, offset=22).astype(float)
        value_area = np.frombuffer(rec[22 + 4 * nlay:COLOUR_AT], dtype=np.uint8)
        if value_area.any():
            undecoded += 1
        colour = tuple(rec[COLOUR_AT:COLOUR_AT + 3])
        nonzero = np.flatnonzero(props)
        layer = int(nonzero[0]) if len(nonzero) == 1 else None
        if kind == 'subsidence':
            layer = None          # surface quantity: no layer unless the source gives one explicitly
        row = col = None
        x = y = float('nan')
        if origin is not None:
            x0, ytop = float(origin[0]), float(origin[1])
            x = float(X) - x0
            y = float(Y) - (ytop - height)
            col = _cell_index(xe, x)
            r = _cell_index(yn, ytop - float(Y))
            row = r
            if row is None or col is None:
                row = col = None
        md = {'pmwin_flag': int(flag), 'world_xy': (float(X), float(Y)), 'layer_proportions': props.tolist(),
              'colour_rgb': colour, 'record_index': i}
        points.append(ObservationPoint(
            id=f'{kind}:{name}', name=name, kind=kind, layer=layer, row=row, column=col, x=x, y=y,
            times=np.empty(0), observed=np.empty(0), simulated=None, units=UNITS[kind],
            source=str(path), metadata=md))
    outside = sum(1 for p in points if not p.inside)
    if outside and origin is not None:
        warnings.append(f'{outside} point(s) outside the model grid')
    if undecoded:
        warnings.append(f'{undecoded} record(s) have non-zero bytes in the value area; '
                        'format unconfirmed, values not decoded')
    meta['undecoded_value_records'] = undecoded
    return ObservationFile(kind, str(path), 'ok', tuple(points), size, count, tuple(warnings), meta)


def discover_pmwin_observations(directory):
    """Map each kind to its file path (or None) in a PMWIN project directory."""
    directory = Path(directory)
    found = {k: None for k in OBSERVATION_KINDS}
    if not directory.is_dir():
        return found
    for p in sorted(directory.iterdir()):
        low = p.name.lower()
        for k in OBSERVATION_KINDS:
            if found[k] is None and any(low.endswith(f'.{sfx}_observation') for sfx in SUFFIXES[k]):
                found[k] = p
    return found


def load_pmwin_observations(directory, grid):
    """Inventory of all five kinds; corrupt files are reported, never guessed."""
    directory = Path(directory)
    grds = sorted(directory.glob('*.grd')) if directory.is_dir() else []
    origin = read_pmwin_grid_origin(grds[0]) if grds else None
    out = []
    for kind, path in discover_pmwin_observations(directory).items():
        if path is None:
            out.append(ObservationFile(kind, None, 'missing', (), 0, 0, ('no file',)))
            continue
        try:
            out.append(read_pmwin_observation_file(path, kind, grid, origin))
        except (ObservationFormatError, OSError) as exc:
            out.append(ObservationFile(kind, str(path), 'error', (), path.stat().st_size if path.exists() else 0,
                                       0, (str(exc),)))
    return out
