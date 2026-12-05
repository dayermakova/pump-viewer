import numpy as np
import pytest
from pump_viewer.io.pmwin import PmwinIboundReader,PmwinFormatError

def test_ibound_and_strt(small):
    b=PmwinIboundReader().read(small/'bas.dat',expected_shape=(2,2,3),expected_nper=1,expected_itmuni=4)
    np.testing.assert_array_equal(b.ibound[0],[[-1,1,1],[1,0,1]])
    assert np.all(b.ibound[1]==-1)
    assert np.all(b.strt[1]==0)
    assert b.strt[0,1,2]==94
    assert b.hnoflo==-999.99
    assert 'Constant' in b.sources['ibound[1]']

def test_mismatched_dimensions(small):
    with pytest.raises(PmwinFormatError,match='dimensions'):
        PmwinIboundReader().read(small/'bas.dat',expected_shape=(2,3,2))

def test_noninteger_ibound_constant(small):
    p=small/'bas.dat'; raw=p.read_bytes().replace(b'Constant -1 IBOUND L2',b'Constant 0.5 IBOUND L2');p.write_bytes(raw)
    with pytest.raises(PmwinFormatError,match='noninteger'):
        PmwinIboundReader().read(p)
