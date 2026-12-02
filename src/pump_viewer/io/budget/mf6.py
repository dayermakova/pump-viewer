"""MF6 CBC whole-model water budget, indexed via FloPy; never sum FLOW-JA-FACE."""
from pathlib import Path
import math
from threading import RLock
import numpy as np
from .reader import BudgetFormatError, BudgetTerm

# Basic GWF sources/sinks; no coupled/advanced package or exchange accounting.
TERMS = frozenset({'CHD', 'WEL', 'DRN', 'GHB', 'RIV', 'RCH', 'RCHA', 'EVT', 'EVTA', 'STO-SS', 'STO-SY', 'STORAGE'})
DIAGNOSTICS = frozenset({'FLOW-JA-FACE', 'DATA-SPDIS', 'DATA-SAT'})


def split_flows(name, data):
    values = np.asarray(data)
    if values.dtype.names is not None:
        if 'q' not in values.dtype.names:
            raise BudgetFormatError(f'{name}: missing q field')
        values = values['q']
    values = np.asarray(values, dtype=np.float64)
    if not np.isfinite(values).all():
        raise BudgetFormatError(f'{name}: nonfinite flow')
    return BudgetTerm(name, float(values[values > 0].sum()), float(-values[values < 0].sum()))


class MF6BudgetSource:
    domain_only = True

    def __init__(self, path, shape, times, deltas):
        from flopy.utils import CellBudgetFile
        self._lock = RLock()
        self.path, self.shape = Path(path), tuple(shape)
        self._file = CellBudgetFile(str(path), precision='double')
        try:
            self._entries = {}
            self._times = {}
            self._deltas = {}
            for i, row in enumerate(self._file.recordarray):
                key = int(row['kstp']) - 1, int(row['kper']) - 1
                name = row['text'].decode('ascii').strip().upper()
                t, dt = float(row['totim']), float(row['delt'])
                if key not in times or not math.isclose(t, times[key], rel_tol=1e-7, abs_tol=1e-7) or not math.isclose(dt, deltas[key], rel_tol=1e-7, abs_tol=1e-7):
                    raise BudgetFormatError(f'CBC time inconsistent with TDIS: {key}')
                if name not in TERMS | DIAGNOSTICS:
                    raise BudgetFormatError(f'MF6 CBC term unsupported: {name}')
                self._entries.setdefault(key, {}).setdefault(name, []).append(i)
                self._times[key], self._deltas[key] = t, dt
            self.keys = tuple(sorted(self._entries, key=lambda k: (k[1], k[0])))
            if not self.keys:
                raise BudgetFormatError('Empty MF6 CBC')
            if any(not (set(self._entries[key]) & TERMS) for key in self.keys):
                raise BudgetFormatError('MF6 CBC contains no supported water-budget terms at a saved step')
        except BaseException:
            self.close()
            raise

    def _key(self, index):
        return self.keys[index]

    def totim(self, index):
        return self._times[self._key(index)]

    def delt(self, index):
        return self._deltas[self._key(index)]

    def get_terms(self, index):
        return tuple(n for n in self._entries[self._key(index)] if n in TERMS)

    def gross_term(self, index, name, mask):
        if not np.all(mask):
            raise BudgetFormatError('MF6 layer/zone budget not supported in MVP')
        parts = []
        with self._lock:
            if self._file is None:
                raise BudgetFormatError('MF6 CBC source is closed')
            for i in self._entries[self._key(index)][name]:
                # Indexed record read; do not aggregate nodes before splitting signs.
                records = self._file.get_data(idx=i)
                if not records:
                    raise BudgetFormatError(f'{name}: missing CBC record {i}')
                for data in records:
                    parts.append(split_flows(name, data))
        return BudgetTerm(name, math.fsum(p.inflow for p in parts), math.fsum(p.outflow for p in parts))

    def face_flows(self, index):
        raise BudgetFormatError('MF6 particle tracking is not supported in MVP')

    def close(self):
        lock = getattr(self, '_lock', None)
        if lock is None:
            return
        with lock:
            if getattr(self, '_file', None) is not None:
                self._file.close()
                self._file = None

    def __del__(self):
        self.close()
