from pathlib import Path
import numpy as np
import pytest
from pump_viewer.io.pmwin import PmwinDiscretReader,PmwinFormatError,PmwinLayerGeometry

def test_asymmetric_and_constant(small):
    d=PmwinDiscretReader().read(small/'discret.dat')
    assert (d.nlay,d.nrow,d.ncol,d.nper,d.itmuni,d.lenuni)==(2,2,3,1,4,0)
    np.testing.assert_array_equal(d.delr,[10,20,30]);np.testing.assert_array_equal(d.delc,[5,15])
    np.testing.assert_array_equal(d.top,[[100,101,102],[90,91,92]])
    assert np.all(d.botm[1]==50)
    assert (d.stress_periods[0].perlen,d.stress_periods[0].flag)==(12,'TR')
    g=PmwinLayerGeometry.from_discret(d).to_structured_grid(d)
    assert g.cell_thickness(0,1,2)==22
    assert g.cell_thickness(1,1,2)==20

def test_bad_trailing_data(small):
    with (small/'discret.dat').open('a') as f:f.write('CORRUPTION\n')
    with pytest.raises(PmwinFormatError,match='trailing'):
        PmwinDiscretReader().read(small/'discret.dat')

def test_bad_laycbd(small):
    p=small/'discret.dat';s=p.read_text().replace('0 0\n','0 1\n',1);p.write_text(s)
    with pytest.raises(PmwinFormatError,match='LAYCBD'):
        PmwinDiscretReader().read(p)

def test_truncated_array(small):
    p=small/'discret.dat';s=p.read_text().splitlines();p.write_text('\n'.join(s[:-4])+'\n')
    with pytest.raises(PmwinFormatError):PmwinDiscretReader().read(p)
