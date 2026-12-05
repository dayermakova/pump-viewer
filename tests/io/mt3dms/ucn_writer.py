"""Test helper: writes a *synthetic* MT3DMS UCN file (single precision, stream).

Used only by tests to exercise the reader; never shipped as project data.
Record per layer: NTRANS, KSTP, KPER (int32), TIME (float32), TEXT (16 bytes),
NCOL, NROW, ILAY (int32), then NROW*NCOL float32 values.
"""
import numpy as np


def write_ucn(path, frames, records, text='CONCENTRATION'):
    """frames: (ntime, nlay, nrow, ncol); records: [(ntrans, kstp, kper, totim)]."""
    frames = np.asarray(frames, dtype=np.float32)
    nt, nlay, nrow, ncol = frames.shape
    assert len(records) == nt
    with open(path, 'wb') as fh:
        for t, (ntrans, kstp, kper, totim) in enumerate(records):
            for k in range(nlay):
                np.array([ntrans, kstp, kper], dtype=np.int32).tofile(fh)
                np.array([totim], dtype=np.float32).tofile(fh)
                fh.write(text.encode().ljust(16)[:16])
                np.array([ncol, nrow, k + 1], dtype=np.int32).tofile(fh)
                frames[t, k].astype(np.float32).tofile(fh)
    return path
