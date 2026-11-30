"""Strict sequential PMWIN fixed-width text arrays."""
import re
from pathlib import Path
import numpy as np
from pump_viewer.core import IncompleteDatasetError

class PmwinFormatError(IncompleteDatasetError):
    pass

class Cursor:
    def __init__(self, path):
        self.path = Path(path)
        raw = self.path.read_bytes()
        if b'\0' in raw[80:]:
            raise PmwinFormatError(f'{path}: unexpected NUL')
        try:
            self.lines = raw.decode('ascii').splitlines()
        except UnicodeDecodeError as exc:
            raise PmwinFormatError(f'{path}: not ASCII') from exc
        self.pos = 0

    def take(self, label):
        if self.pos >= len(self.lines):
            raise PmwinFormatError(f'{self.path}:{self.pos+1}: EOF reading {label}')
        line = self.lines[self.pos]
        self.pos += 1
        return line

    def finish(self):
        if any(x.strip() for x in self.lines[self.pos:]):
            raise PmwinFormatError(f'{self.path}:{self.pos+1}: trailing data')

def number(s):
    try:
        n = float(s.strip().replace('D','E').replace('d','e'))
    except ValueError as exc:
        raise PmwinFormatError(f'invalid number {s!r}') from exc
    if not np.isfinite(n):
        raise PmwinFormatError(f'nonfinite value {s!r}')
    return n

def array(c, size, name, integer=False, row_width=None):
    control = c.take(name+' control'); line_no = c.pos
    match = re.match(r'^\s*Constant\s+(\S+)', control, re.I)
    if match:
        value = number(match[1])
        if integer and not value.is_integer():
            raise PmwinFormatError(f'{name}: noninteger Constant')
        return np.full(size, value, dtype=np.int32 if integer else np.float64), f'Constant, line {line_no}'
    try:
        locat = int(control[:10]); mul = number(control[10:20]); fmt = control[20:40].strip(); iprn = int(control[40:50])
    except ValueError as exc:
        raise PmwinFormatError(f'{c.path}:{line_no}: bad control {name}') from exc
    match = re.fullmatch(r'\(\s*(\d+)\s*([GIFED])\s*(\d+)(?:\.\d+)?\s*\)',fmt,re.I)
    if not match or locat <= 0:
        raise PmwinFormatError(f'{c.path}:{line_no}: unsupported LOCAT/FMTIN {fmt!r}')
    per,kind,width = int(match[1]),match[2].upper(),int(match[3])
    if not 0 < per <= 1000 or not 0 < width <= 100 or (integer != (kind=='I')):
        raise PmwinFormatError(f'{name}: incompatible format {fmt}')
    if row_width is None: row_width=size
    if size % row_width:
        raise PmwinFormatError(f'{name}: invalid row width')
    values=[]
    for grid_row in range(size//row_width):
      written=0
      while written<row_width:
        row=c.take(name+' data'); n=min(per,row_width-written)
        if row[n*width:].strip():
            raise PmwinFormatError(f'{c.path}:{c.pos}: extra {name} data')
        for j in range(n):
            field=row[j*width:(j+1)*width]
            if not field.strip():
                raise PmwinFormatError(f'{c.path}:{c.pos}: missing {name} data')
            val=number(field)*mul
            if integer and not val.is_integer():
                raise PmwinFormatError(f'{name}: noninteger multiplied IBOUND')
            values.append(val)
        written+=n
    return np.asarray(values,dtype=np.int32 if integer else np.float64), f'fixed-field {fmt}, LOCAT={locat}, CNSTNT={mul:g}, IPRN={iprn}, line {line_no}'
