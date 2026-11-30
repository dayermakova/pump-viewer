"""Physical record offsets and output-frame boundaries."""
from __future__ import annotations

from dataclasses import dataclass
from typing import ClassVar

from pump_viewer.core import TimeAxis, TimePoint, TimeUnit
from .binary_probe import BinaryHeadError, ProbeResult


class IncompleteFrameError(BinaryHeadError):
    """A requested full output frame has missing layer records."""


@dataclass(frozen=True)
class HeadRecord:
    """Public 0-based indices; raw 1-based fields retained explicitly."""
    kstp: int
    kper: int
    pertim: float
    totim: float
    ilay: int
    header_offset: int
    data_offset: int
    data_nbytes: int
    raw_kstp: int
    raw_kper: int
    raw_ilay: int


@dataclass(frozen=True)
class HeadFrame:
    INCOMPLETE_FRAME: ClassVar[str] = 'INCOMPLETE_FRAME'
    sequence_id: int
    kstp: int
    kper: int
    pertim: float
    totim: float
    layers: tuple[HeadRecord, ...]
    missing_layers: tuple[int, ...]

    @property
    def status(self) -> str:
        return self.INCOMPLETE_FRAME if self.missing_layers else 'COMPLETE'

    @property
    def complete(self) -> bool:
        return not self.missing_layers

    def layer(self, layer: int) -> HeadRecord:
        for record in self.layers:
            if record.ilay == layer:
                return record
        raise IncompleteFrameError(f'INCOMPLETE_FRAME: output {self.sequence_id} missing layer {layer}')


class HeadRecordIndex:
    INCOMPLETE_FRAME: ClassVar[str] = 'INCOMPLETE_FRAME'

    def __init__(self, probe: ProbeResult, *, nlay: int | None = None):
        raw = probe.records
        if not raw:
            raise BinaryHeadError('empty record index')
        if nlay is None:
            nlay = max(r.raw_ilay for r in raw)
        if type(nlay) is not int or nlay <= 0:
            raise ValueError('nlay must be positive')
        self.format = probe.format
        self.nlay = nlay
        self.nrow = raw[0].nrow
        self.ncol = raw[0].ncol
        self.records = tuple(HeadRecord(r.raw_kstp - 1, r.raw_kper - 1,
                                        r.pertim, r.totim, r.raw_ilay - 1,
                                        r.header_offset, r.data_offset, r.data_nbytes,
                                        r.raw_kstp, r.raw_kper, r.raw_ilay) for r in raw)
        frames: list[HeadFrame] = []
        current: list[HeadRecord] = []
        current_key = None
        seen: set[int] = set()

        def finish() -> None:
            if not current:
                return
            first = current[0]
            frames.append(HeadFrame(len(frames), first.kstp, first.kper, first.pertim,
                                    first.totim, tuple(current),
                                    tuple(k for k in range(nlay) if k not in seen)))

        for record in self.records:
            if record.ilay >= nlay:
                raise BinaryHeadError(f'ILAY {record.raw_ilay} exceeds nlay {nlay}')
            key = (record.kper, record.kstp, record.pertim, record.totim)
            if current and (key != current_key or record.ilay in seen):
                finish()
                current = []
                seen = set()
            if frames:
                previous = frames[-1]
                if record.kper < previous.kper or (record.kper == previous.kper and record.kstp < previous.kstp):
                    raise BinaryHeadError('nonmonotonic KPER/KSTP output sequence')
                if record.totim < previous.totim:
                    raise BinaryHeadError('nonmonotonic TOTIM output sequence')
            current_key = key
            current.append(record)
            seen.add(record.ilay)
        finish()
        self.frames = tuple(frames)

    @property
    def times(self) -> tuple[float, ...]:
        return tuple(frame.totim for frame in self.frames)

    @property
    def incomplete_frames(self) -> tuple[HeadFrame, ...]:
        return tuple(f for f in self.frames if not f.complete)

    def time_axis(self, unit: TimeUnit = TimeUnit.UNKNOWN) -> TimeAxis:
        return TimeAxis(tuple(TimePoint(f.kstp, f.kper, f.pertim, f.totim, f.sequence_id)
                              for f in self.frames), unit=unit)

    def frame(self, index: int) -> HeadFrame:
        if type(index) is not int or not 0 <= index < len(self.frames):
            raise IndexError(f'time index {index!r} outside [0, {len(self.frames)})')
        return self.frames[index]
