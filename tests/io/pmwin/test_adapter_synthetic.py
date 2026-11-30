import struct
import numpy as np
import pytest
from pump_viewer.core import IncompleteDatasetError
from pump_viewer.io.pmwin import PmwinAdapter,PmwinFormatError

def test_adapter(small):
    a=PmwinAdapter(small);d=a.load()
    try:
        assert d.grid.shape==(2,2,3)
        assert d.transform.cell_center(0,0)==(5,17.5)
        assert d.transform.cell_center(1,2)==(45,7.5)
        assert len(d.heads.time_axis)==1
        assert d.heads.time_axis.by_index(0).totim==12
        assert d.heads.time_axis.by_index(0).kstp==1
        np.testing.assert_array_equal(d.get_layer_heads(0,1),[[6,7,8],[9,10,11]])
        assert d.metadata.hdry is None
        assert d.metadata.hnoflo==-999.99
        assert 'strt[1]' in d.metadata.geometry_provenance
        assert len(d.metadata.source_hashes)==3
    finally:d.close()

def test_missing_heads_is_error(small):
    (small/'last_heads.bin').unlink()
    with pytest.raises(IncompleteDatasetError,match='neither heads.dat'):
        PmwinAdapter(small).load()

def test_binary_dimension_mismatch(small):
    p=small/'last_heads.bin';raw=bytearray(p.read_bytes())
    struct.pack_into('<i',raw,36,4) # first record NROW (offset 36)
    p.write_bytes(raw)
    with pytest.raises(Exception):PmwinAdapter(small).load()

def test_bas_disagreement(small):
    p=small/'bas.dat';raw=p.read_bytes().replace(b'2 2 3 1 4',b'2 3 2 1 4');p.write_bytes(raw)
    with pytest.raises(PmwinFormatError,match='dimensions'):
        PmwinAdapter(small).load()
