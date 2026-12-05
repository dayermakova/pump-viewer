"""BAS5 IBOUND and STRT with original signs, constants and NUL header."""
from dataclasses import dataclass
from pathlib import Path
import numpy as np
from ._text_arrays import Cursor,PmwinFormatError,array,number

@dataclass
class PmwinBas:
    ibound: np.ndarray
    strt: np.ndarray
    hnoflo: float
    iapart: int
    istrt: int
    sources: dict[str,str]
    dimensions: tuple[int,int,int,int,int]

class PmwinIboundReader:
    def read(self,path,*,expected_shape=None,expected_nper=None,expected_itmuni=None):
        c=Cursor(path)
        head=c.take('BAS header')
        if '\x00' in head[1:]:
            raise PmwinFormatError(f'{path}: misplaced NUL')
        c.take('BAS second header')
        fields=c.take('BAS dimensions').split()
        try:
            dims=tuple(map(int,fields))
        except ValueError as exc:
            raise PmwinFormatError(f'{path}: invalid BAS dimensions') from exc
        if len(dims)!=5 or min(dims)<=0:
            raise PmwinFormatError(f'{path}: expected five positive BAS dimensions')
        nlay,nrow,ncol,nper,itmuni=dims
        if expected_shape is not None and dims[:3]!=tuple(expected_shape):
            raise PmwinFormatError(f'{path}: BAS dimensions {dims[:3]} != DIS {expected_shape}')
        if expected_nper is not None and nper!=expected_nper:
            raise PmwinFormatError(f'{path}: BAS NPER {nper} != DIS {expected_nper}')
        if expected_itmuni is not None and itmuni!=expected_itmuni:
            raise PmwinFormatError(f'{path}: BAS ITMUNI {itmuni} != DIS {expected_itmuni}')
        if c.take('BAS options').strip().upper()!='FREE':
            raise PmwinFormatError(f'{path}: expected FREE option')
        opts=c.take('IAPART ISTRT').split()
        try:
            if len(opts)!=2: raise ValueError('two fields expected')
            iapart,istrt=map(int,opts)
        except ValueError as exc:
            raise PmwinFormatError(f'{path}: invalid IAPART ISTRT') from exc
        sources={}
        def layers(name,integer):
            a=[]
            for k in range(nlay):
                key=f'{name}[{k}]'
                values,method=array(c,nrow*ncol,key,integer=integer,row_width=ncol)
                sources[key]=f'{Path(path)}; {method}; confirmed: file parsing'
                a.append(values.reshape(nrow,ncol))
            return np.stack(a)
        ibound=layers('ibound',True)
        hnoflo=number(c.take('HNOFLO'))
        sources['hnoflo']=f'{Path(path)}; BAS scalar; confirmed: file parsing'
        strt=layers('strt',False)
        trailing=[x.split() for x in c.lines[c.pos:] if x.strip()]
        if len(trailing)!=nper:
            raise PmwinFormatError(f'{path}: expected {nper} trailing BAS periods, got {len(trailing)}')
        for f in trailing:
            if len(f)!=3 or number(f[0])<=0 or number(f[2])<=0:
                raise PmwinFormatError(f'{path}: invalid BAS period')
            try:
                if int(f[1])<=0: raise ValueError('NSTP<=0')
            except ValueError as exc:
                raise PmwinFormatError(f'{path}: invalid BAS NSTP') from exc
        return PmwinBas(ibound,strt,hnoflo,iapart,istrt,sources,dims)
