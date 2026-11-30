"""ICBUND from an MT3DMS BTN file (via flopy). Never substituted by MODFLOW IBOUND."""
from __future__ import annotations
import contextlib, io, warnings
from pathlib import Path
import numpy as np
from .model import IcbundMask


def _load_btn(btn, nam=None):
    import flopy
    with warnings.catch_warnings(), contextlib.redirect_stdout(io.StringIO()):
        warnings.simplefilter('ignore')
        if nam is not None:
            m = flopy.mt3d.Mt3dms.load(Path(nam).name, model_ws=str(Path(nam).parent), load_only=['btn'],
                                       verbose=False, exe_name=None)
            return m.btn
        m = flopy.mt3d.Mt3dms(modelname='pv_probe', model_ws=str(Path(btn).parent))
        return flopy.mt3d.Mt3dBtn.load(str(btn), m)


def read_icbund(btn_path, grid_shape, nam_path=None):
    """Return an IcbundMask; 'unknown' when no BTN, an error text when unreadable.

    The returned mask also carries BTN metadata (CINACT, units) in ``meta``.
    """
    if btn_path is None:
        return IcbundMask(None, 'unknown', 'unknown (no BTN file)')
    p = Path(btn_path)
    if not p.is_file():
        return IcbundMask(None, str(p), 'unknown (BTN file missing)')
    try:
        btn = _load_btn(p, nam_path)
        icb = np.array(btn.icbund.array, dtype=np.int64)
    except Exception as exc:
        return IcbundMask(None, str(p), f'unreadable BTN: {type(exc).__name__}: {exc}')
    if tuple(icb.shape) != tuple(grid_shape):
        return IcbundMask(None, str(p), f'shape mismatch: ICBUND {tuple(icb.shape)} vs grid {tuple(grid_shape)}')
    mask = IcbundMask(icb, str(p), 'ok')
    mask.meta = dict(cinact=float(btn.cinact), tunit=str(btn.tunit).strip(), lunit=str(btn.lunit).strip(),
                     munit=str(btn.munit).strip(), ncomp=int(btn.ncomp), mcomp=int(btn.mcomp))
    return mask
