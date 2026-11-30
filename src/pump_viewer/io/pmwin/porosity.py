"""Effective-porosity discovery without guessing undocumented binary layouts.

PMWIN's documented ASCII matrix format is NCOL NROW followed by values in
row order. Accept one matrix per layer (or a full uniform scalar / full-grid
text export explicitly named for porosity). Native .POR is a private binary
format; do not reinterpret an unknown header as porosity.
"""
from pathlib import Path
import re
import numpy as np
from ._text_arrays import Cursor, array, PmwinFormatError

DEFAULT_POROSITY = 0.25


def _read_text(path, shape):
    nlay, nrow, ncol = shape
    lines = path.read_text(encoding='ascii').splitlines()
    lines = [line.split('#', 1)[0].strip() for line in lines]
    lines = [line for line in lines if line]
    if not lines:
        raise ValueError('empty porosity file')
    tokens = re.split(r'[\s,]+', ' '.join(lines))
    if lines[0].lower().startswith('constant'):
        # A single explicit constant is a whole-model scalar; otherwise
        # parse a complete sequence of MODFLOW fixed-field arrays below.
        if len(tokens) == 2:
            return np.full(shape, float(tokens[1].replace('D','E').replace('d','e')))
    try:
        vals = np.array([float(v.replace('D','E').replace('d','e')) for v in tokens])
    except ValueError:
        cursor = Cursor(path)
        values = [array(cursor, nrow*ncol, f'porosity layer {k+1}', row_width=ncol)[0]
                  for k in range(nlay)]
        cursor.finish()
        return np.asarray(values).reshape(shape)
    if vals.size == 1:
        return np.full(shape, vals[0])
    # Explicit NCOL NROW header for each layer, as exported by PMWIN.
    stride = nrow*ncol+2
    if vals.size == nlay*stride:
        chunks = vals.reshape(nlay, stride)
        if np.all(chunks[:,:2] == [ncol,nrow]):
            return chunks[:,2:].reshape(shape)
    if vals.size == nlay*nrow*ncol:
        if vals.size >= 2 and vals[0] == ncol and vals[1] == nrow:
            # Looks like a truncated/partial 'NCOL NROW' matrix sequence: ambiguous, never guess.
            raise ValueError('ambiguous porosity file (NCOL NROW header with a wrong value count)')
        return vals.reshape(shape)
    raise ValueError('porosity dimensions do not match the model')


SOURCE_USER = 'User override'
SOURCE_PROJECT = 'Project porosity'
SOURCE_DEFAULT = 'Assumed default'
ORIGIN_USER, ORIGIN_PROJECT, ORIGIN_DEFAULT = 0, 1, 2
ORIGIN_LABELS = {ORIGIN_USER: SOURCE_USER, ORIGIN_PROJECT: SOURCE_PROJECT, ORIGIN_DEFAULT: SOURCE_DEFAULT}
NATIVE_DEFERRED = ('binary layout of the native PMWIN .POR is not verified: not decoded (DEFERRED); '
                   'use a PMWIN ASCII export (effective_porosity.dat) or a user value')


def classify_porosity(values, ibound):
    """Diagnostic masks over ACTIVE cells; values are never changed, clipped or rescaled.

    valid: finite and 0 < n <= 1; zero: n == 0 (not usable for velocity);
    suspect: n < 0 or n > 1; missing: NaN / Inf. Inactive cells stay under IBOUND.
    """
    v = np.asarray(values, dtype=float)
    active = np.asarray(ibound) != 0
    finite = np.isfinite(v)
    with np.errstate(invalid='ignore'):
        valid = active & finite & (v > 0) & (v <= 1)
        zero = active & finite & (v == 0)
        suspect = active & finite & ((v < 0) | (v > 1))
    missing = active & ~finite
    return dict(active=active, valid=valid, zero=zero, suspect=suspect, missing=missing)


def inspect_native_por(path, shape=None):
    """Structure report for an undecoded native .POR (no interpretation of values)."""
    import hashlib
    path = Path(path)
    data = path.read_bytes()
    info = dict(path=str(path), size=len(data), sha256=hashlib.sha256(data).hexdigest(),
                head_hex=data[:64].hex(), printable_head=''.join(chr(b) if 32 <= b < 127 else '.' for b in data[:64]))
    if shape is not None:
        n = int(np.prod(shape))
        info['cells'] = n
        info['size_minus_float32_array'] = len(data) - 4 * n
        info['size_minus_float64_array'] = len(data) - 8 * n
    return info


def read_effective_porosity(directory, grid, ibound):
    """Return (raw field or None, source note, path or None). Never infer storage/yield.

    The returned field is the file's values unchanged (read-only), including
    zero / suspect / missing cells; use :func:`effective_porosity` for velocity.
    A native binary .POR is never decoded speculatively.
    """
    directory = Path(directory)
    candidates = sorted(p for p in directory.iterdir() if p.is_file() and
        (p.name.lower() in {'effective_porosity.dat', 'porosity.dat', 'porosity.txt', 'effective_porosity.txt'}
         or p.suffix.lower() == '.por'))
    if not candidates:
        return None, 'No effective-porosity file found', None
    # Prefer an explicit text export if the native binary is also present.
    text = [p for p in candidates if p.suffix.lower() != '.por']
    if not text:
        if len(candidates) != 1:
            return None, 'Multiple native .POR files; source ambiguous', None
        info = inspect_native_por(candidates[0])
        return None, f'Native {candidates[0].name} ({info["size"]} B): {NATIVE_DEFERRED}', None
    if len(text) != 1:
        return None, 'Multiple effective-porosity files; source ambiguous', None
    path = text[0]
    try:
        field = _read_text(path, grid.shape)
        masks = classify_porosity(field, ibound)
        if not np.any(masks['active']):
            raise ValueError('no active cells')
        if not np.any(masks['valid']):
            raise ValueError('no active cell with 0 < porosity <= 1')
        field = np.array(field, dtype=float)
        field.setflags(write=False)
        bad = {k: int(masks[k].sum()) for k in ('zero', 'suspect', 'missing') if masks[k].any()}
        note = f'Project effective porosity: {path.name}'
        if bad:
            note += ' (' + ', '.join(f'{v} {k}' for k, v in bad.items()) + ' active cells → Assumed default 0.25 for velocity)'
        return field, note, path
    except (OSError, UnicodeError, ValueError, PmwinFormatError) as exc:
        return None, f'Cannot read effective porosity from {path.name}: {exc}', None


def effective_porosity(field, ibound, override=None, field_source=None):
    """Porosity used for pore velocity, by priority: user override > verified project > 0.25.

    Returns (values, origin, label): values is a float (uniform) or an array
    (spatial, never the source array itself); origin is an int code or an int8
    array of ORIGIN_* per cell. Invalid project cells fall back to 0.25 and are
    marked Assumed default; the source array is not modified.
    """
    if override is not None:
        ov = np.asarray(override, dtype=float)
        if ov.ndim == 0:
            if not (np.isfinite(ov) and 0 < ov <= 1):
                raise ValueError('user porosity must be in (0, 1]')
            return float(ov), ORIGIN_USER, f'{SOURCE_USER}: {float(ov):g}'
        m = classify_porosity(ov, ibound)
        if np.any(m['active'] & ~m['valid']):
            raise ValueError('user porosity field must be in (0, 1] on active cells')
        vals = np.where(m['active'], ov, DEFAULT_POROSITY)
        return vals, np.full(vals.shape, ORIGIN_USER, np.int8), f'{SOURCE_USER}: spatial field'
    if field is not None:
        m = classify_porosity(field, ibound)
        if np.any(m['valid']):
            vals = np.where(m['valid'], np.asarray(field, dtype=float), DEFAULT_POROSITY)
            origin = np.where(m['valid'], ORIGIN_PROJECT, ORIGIN_DEFAULT).astype(np.int8)
            n_fill = int((m['active'] & ~m['valid']).sum())
            name = str(field_source or 'project file').split(': ', 1)[-1].split(' (', 1)[0]
            label = f'{SOURCE_PROJECT}: {name}'
            if n_fill:
                label += f'; {n_fill} active cells {SOURCE_DEFAULT} {DEFAULT_POROSITY:g}'
            return vals, origin, label
    return DEFAULT_POROSITY, ORIGIN_DEFAULT, f'{SOURCE_DEFAULT}: {DEFAULT_POROSITY:g} (no verified project porosity)'


def origin_at(origin, cell):
    o = origin if np.ndim(origin) == 0 else origin[cell]
    return ORIGIN_LABELS[int(o)]
