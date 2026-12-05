"""Strict probe for MODFLOW structured binary head records.

Supports unmarked records, a single Fortran record enclosing header and data,
and separate Fortran records enclosing header and data. Markers are signed
32-bit byte counts, using the same byte order as the payload.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import math
import os
import struct
from pump_viewer.analysis.work import checkpoint


class BinaryHeadError(ValueError):
    """Malformed or unsupported binary-head file."""


class AmbiguousBinaryHeadError(BinaryHeadError):
    """More than one structural interpretation passed validation."""


@dataclass(frozen=True)
class BinaryHeadFormat:
    precision: str  # single | double
    endian: str  # little | big
    markers: str  # none | combined | split

    @property
    def byteorder(self) -> str:
        return '<' if self.endian == 'little' else '>'

    @property
    def float_dtype(self) -> str:
        return self.byteorder + ('f4' if self.precision == 'single' else 'f8')

    @property
    def header_struct(self) -> struct.Struct:
        return struct.Struct(self.byteorder + ('iiff16siii' if self.precision == 'single' else 'iidd16siii'))

    @property
    def value_bytes(self) -> int:
        return 4 if self.precision == 'single' else 8


@dataclass(frozen=True)
class RawHeadRecord:
    raw_kstp: int
    raw_kper: int
    pertim: float
    totim: float
    text: str
    ncol: int
    nrow: int
    raw_ilay: int
    header_offset: int
    data_offset: int
    data_nbytes: int


@dataclass(frozen=True)
class ProbeResult:
    format: BinaryHeadFormat
    records: tuple[RawHeadRecord, ...]


class BinaryHeadProbe:
    """Probe eight? Twelve hypotheses: 2 precision × 2 endian × 3 framing.

    ``expected_nlay`` is strongly recommended: a header alone cannot tell
    whether the highest layer is missing from every output frame.
    """

    def __init__(self, *, expected_text: str = 'HEAD', expected_nlay: int | None = None,
                 expected_nrow: int | None = None, expected_ncol: int | None = None,
                 max_dimension: int = 1_000_000):
        if not expected_text or len(expected_text.encode('ascii')) > 16:
            raise ValueError('expected_text must be 1..16 ASCII bytes')
        for name, value in (('expected_nlay', expected_nlay), ('expected_nrow', expected_nrow),
                            ('expected_ncol', expected_ncol)):
            if value is not None and (type(value) is not int or value <= 0):
                raise ValueError(f'{name} must be a positive integer')
        if type(max_dimension) is not int or max_dimension <= 0:
            raise ValueError('max_dimension must be positive')
        self.expected_text = expected_text
        self.expected_nlay = expected_nlay
        self.expected_nrow = expected_nrow
        self.expected_ncol = expected_ncol
        self.max_dimension = max_dimension

    def probe(self, path: str | os.PathLike[str]) -> ProbeResult:
        path = Path(path)
        size = path.stat().st_size
        if not size:
            raise BinaryHeadError(f'{path}: empty binary-head file')
        successes: list[ProbeResult] = []
        failures: list[str] = []
        with path.open('rb') as handle:
            for precision in ('single', 'double'):
                for endian in ('little', 'big'):
                    for markers in ('none', 'combined', 'split'):
                        fmt = BinaryHeadFormat(precision, endian, markers)
                        try:
                            handle.seek(0)
                            records = self._scan(handle, size, fmt)
                            successes.append(ProbeResult(fmt, tuple(records)))
                        except BinaryHeadError as exc:
                            failures.append(f'{precision}/{endian}/{markers}: {exc}')
        if len(successes) > 1:
            candidates = ', '.join(f'{r.format.precision}/{r.format.endian}/{r.format.markers}' for r in successes)
            raise AmbiguousBinaryHeadError(f'{path}: ambiguous binary-head format: {candidates}')
        if not successes:
            raise BinaryHeadError(f'{path}: no valid binary-head interpretation. ' + '; '.join(failures))
        return successes[0]

    def _scan(self, handle, size: int, fmt: BinaryHeadFormat) -> list[RawHeadRecord]:
        offset = 0
        records: list[RawHeadRecord] = []
        header = fmt.header_struct
        marker = struct.Struct(fmt.byteorder + 'i')
        first_shape: tuple[int, int] | None = None

        def marker_at(position: int, expected: int, context: str) -> None:
            if position + 4 > size:
                raise BinaryHeadError(f'truncated {context} marker at offset {position}')
            handle.seek(position)
            actual = marker.unpack(handle.read(4))[0]
            if actual != expected:
                raise BinaryHeadError(f'{context} marker at offset {position}: {actual} != {expected}')

        while offset < size:
            if len(records)%128==0: checkpoint()
            start = offset
            if fmt.markers != 'none':
                if offset + 4 > size:
                    raise BinaryHeadError(f'truncated leading marker at offset {offset}')
                handle.seek(offset)
                leading = marker.unpack(handle.read(4))[0]
                offset += 4
            if offset + header.size > size:
                raise BinaryHeadError(f'truncated header at offset {offset}: need {header.size} bytes')
            header_offset = offset
            handle.seek(offset)
            kstp, kper, pertim, totim, raw_text, ncol, nrow, ilay = header.unpack(handle.read(header.size))
            if not 1 <= kstp <= 2_147_483_647 or not 1 <= kper <= 2_147_483_647:
                raise BinaryHeadError(f'invalid KSTP/KPER at offset {header_offset}: {kstp}/{kper}')
            if not math.isfinite(pertim) or not math.isfinite(totim) or pertim < 0 or totim < 0:
                raise BinaryHeadError(f'invalid PERTIM/TOTIM at offset {header_offset}')
            try:
                label = raw_text.decode('ascii').strip(' \x00')
            except UnicodeDecodeError as exc:
                raise BinaryHeadError(f'non-ASCII TEXT at offset {header_offset}') from exc
            if label != self.expected_text:
                raise BinaryHeadError(f'unknown TEXT {label!r} at offset {header_offset}; expected {self.expected_text!r}')
            if not (1 <= nrow <= self.max_dimension and 1 <= ncol <= self.max_dimension):
                raise BinaryHeadError(f'invalid NROW/NCOL at offset {header_offset}: {nrow}/{ncol}')
            if first_shape is None:
                first_shape = (nrow, ncol)
            elif first_shape != (nrow, ncol):
                raise BinaryHeadError(f'inconsistent grid dimensions at offset {header_offset}')
            if self.expected_nrow is not None and nrow != self.expected_nrow:
                raise BinaryHeadError(f'NROW {nrow} != expected {self.expected_nrow}')
            if self.expected_ncol is not None and ncol != self.expected_ncol:
                raise BinaryHeadError(f'NCOL {ncol} != expected {self.expected_ncol}')
            if not (1 <= ilay <= (self.expected_nlay or self.max_dimension)):
                raise BinaryHeadError(f'invalid ILAY {ilay} at offset {header_offset}')
            length = nrow * ncol * fmt.value_bytes
            offset += header.size
            if fmt.markers == 'combined':
                if leading != header.size + length:
                    raise BinaryHeadError(f'combined leading marker at {start}: {leading} != {header.size + length}')
            elif fmt.markers == 'split':
                if leading != header.size:
                    raise BinaryHeadError(f'header leading marker at {start}: {leading} != {header.size}')
                marker_at(offset, header.size, 'header trailing')
                offset += 4
                marker_at(offset, length, 'data leading')
                offset += 4
            data_offset = offset
            if offset + length > size:
                raise BinaryHeadError(f'truncated data at offset {offset}: need {length} bytes, file size {size}')
            offset += length
            if fmt.markers != 'none':
                marker_at(offset, header.size + length if fmt.markers == 'combined' else length,
                          'record trailing' if fmt.markers == 'combined' else 'data trailing')
                offset += 4
            records.append(RawHeadRecord(kstp, kper, float(pertim), float(totim), label,
                                         ncol, nrow, ilay, header_offset, data_offset, length))
        if offset != size or not records:
            raise BinaryHeadError(f'incomplete scan: offset {offset}, file size {size}')
        return records
