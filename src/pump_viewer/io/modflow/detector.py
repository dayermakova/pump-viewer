"""Classify classic name files without relying on filename extensions."""
from __future__ import annotations
from dataclasses import dataclass
from pathlib import Path
import shlex


class LegacyModflowError(ValueError):
    """User-facing error for an unsupported or incomplete classic MODFLOW project."""


@dataclass(frozen=True)
class NamEntry:
    kind: str
    unit: int
    filename: str
    status: str = ''


@dataclass(frozen=True)
class FormatInfo:
    path: Path
    variant: str
    entries: tuple[NamEntry, ...]

    def files(self, kind: str) -> tuple[Path, ...]:
        return tuple(self.path.parent / e.filename for e in self.entries if e.kind == kind.upper())


def resolve_nam(path: str | Path) -> Path:
    p = Path(path).expanduser().resolve()
    if p.is_dir():
        names = sorted(x for x in p.iterdir() if x.is_file() and x.suffix.lower() == '.nam')
        if len(names) != 1:
            raise LegacyModflowError(f'{p}: .nam files found: {len(names)}; specify one .nam file explicitly')
        p = names[0]
    if not p.is_file():
        raise LegacyModflowError(f'{p}: NAM file not found')
    return p


class ModelFormatDetector:
    def detect(self, path: str | Path) -> FormatInfo:
        p = resolve_nam(path)
        entries = []
        try:
            for number, line in enumerate(p.read_text(encoding='utf-8-sig', errors='replace').splitlines(), 1):
                line = line.split('#', 1)[0].strip()
                if not line or line.startswith('!'):
                    continue
                parts = shlex.split(line, comments=False, posix=True)
                if len(parts) < 3:
                    raise LegacyModflowError(f'{p}:{number}: invalid NAM record: {line}')
                kind = parts[0].upper()
                try:
                    unit = int(parts[1])
                except ValueError as exc:
                    raise LegacyModflowError(f'{p}:{number}: invalid unit number {parts[1]}') from exc
                entries.append(NamEntry(kind, unit, parts[2], ' '.join(parts[3:])))
        except OSError as exc:
            raise LegacyModflowError(f'{p}: cannot read NAM: {exc}') from exc
        types = {e.kind for e in entries}
        if 'DIS' not in types and ((p.parent / 'discret.dat').exists() or 'BAS5' in types):
            return FormatInfo(p, 'pmwin', tuple(entries))
        if 'DIS' not in types:
            raise LegacyModflowError(f'{p}: missing package DIS')
        if 'BAS6' not in types:
            raise LegacyModflowError(f'{p}: missing package BAS6')
        props = types & {'UPW', 'LPF', 'BCF6', 'BCF'}
        if len(props) != 1:
            raise LegacyModflowError(f'{p}: exactly one UPW, LPF or BCF package required; found: {sorted(props)}')
        nwt = 'NWT' in types
        if ('UPW' in props) != nwt:
            raise LegacyModflowError(f'{p}: NWT/UPW and LPF/BCF conflict: check package declarations')
        if nwt and 'PCG' in types:
            raise LegacyModflowError(f'{p}: both NWT and PCG specified')
        if 'OC' not in types:
            raise LegacyModflowError(f'{p}: missing required package OC')
        if any(e.unit <= 0 for e in entries if e.kind not in {'LIST'}):
            raise LegacyModflowError(f'{p}: package unit number must be positive')
        units = {}
        for e in entries:
            if e.unit in units and e.unit > 0:
                raise LegacyModflowError(f'{p}: duplicate unit number {e.unit}: {units[e.unit]} and {e.kind}')
            units[e.unit] = e.kind
        return FormatInfo(p, 'mfnwt' if nwt else 'mf2005', tuple(entries))
