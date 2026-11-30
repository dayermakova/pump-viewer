"""Test helper: writes a SYNTHETIC MODFLOW deformation array file (stream, ULASAV layout).

KSTP, KPER (int32), PERTIM, TOTIM (float32/64), TEXT (16, right-justified), NCOL, NROW, ILAY
(int32), NROW*NCOL reals. Never project data.
"""
import numpy as np


def write_records(path, records, precision='single'):
    """records: [(kstp, kper, pertim, totim, text, ilay, 2-D array)]"""
    real = np.float32 if precision == 'single' else np.float64
    with open(path, 'wb') as fh:
        for kstp, kper, pertim, totim, text, ilay, a in records:
            a = np.asarray(a)
            np.array([kstp, kper], np.int32).tofile(fh)
            np.array([pertim, totim], real).tofile(fh)
            fh.write(text.encode().rjust(16)[:16])
            np.array([a.shape[1], a.shape[0], ilay], np.int32).tofile(fh)
            a.astype(real).tofile(fh)
    return path


def fixture_records(nlay, nrow, ncol, comp_layers=(1, 3), totims=(10.0, 40.0, 100.0), seed=0):
    """Distinct values per layer/row/column (detects transposition / layer mix-ups);
    negative values included (sign must be kept)."""
    rng = np.random.default_rng(seed)
    rr, cc = np.meshgrid(np.arange(nrow), np.arange(ncol), indexing='ij')
    cone = np.exp(-(((rr - nrow * 0.45) / (nrow * 0.22)) ** 2 + ((cc - ncol * 0.6) / (ncol * 0.25)) ** 2))
    recs, truth_c, truth_s = [], {}, {}
    for t, totim in enumerate(totims):
        f = (t + 1) / len(totims)
        s = 0.012 * f * cone + 0.0001 * rr - 0.0002 * (cc == 0)      # metres, small negative strip
        recs.append((1, t + 1, totim, totim, 'SUBSIDENCE', 1, s))
        truth_s[t] = s
        for k in comp_layers:
            c = (0.004 * k) * f * cone + 0.00001 * cc + rng.normal(0, 1e-5, (nrow, ncol))
            recs.append((1, t + 1, totim, totim, 'LAYER COMPACTION', k, c))
            truth_c[(t, k)] = c
    return recs, truth_c, truth_s
