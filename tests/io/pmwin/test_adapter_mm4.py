"""Real-source acceptance; skip only the checks whose files are absent."""
from pathlib import Path
import os
import hashlib
import numpy as np
import pytest
from pump_viewer.io.pmwin import PmwinDiscretReader,PmwinIboundReader,PmwinAdapter

ROOT=Path(os.environ['PMWIN_MM4_DIR']) if os.environ.get('PMWIN_MM4_DIR') else Path('__mm4_external_data_not_configured__')
DIS=ROOT/'discret.dat'; BAS=ROOT/'bas.dat';HEAD=ROOT/'last_heads.bin'

@pytest.mark.skipif(not (DIS.exists() and BAS.exists()),reason='original mm4 files unavailable')
def test_mm4_geometry_ibound():
    d=PmwinDiscretReader().read(DIS)
    b=PmwinIboundReader().read(BAS,expected_shape=(5,208,209),expected_nper=1,expected_itmuni=4)
    assert d.top.shape==(208,209) and d.botm.shape==(5,208,209)
    assert d.nlay==5 and d.nrow==208 and d.ncol==209
    assert d.delr.sum()==2090 and d.delc.sum()==2080
    assert np.all(d.delr==10) and np.all(d.delc==10)
    assert d.top[0,0]==158.9 and d.top[-1,-1]==146.2
    assert d.top[104,104]==155.2 and d.botm[0,104,104]==147.3
    assert d.top[93,108]==155.1 and d.botm[0,93,108]==147.8
    assert np.all(d.botm[4]==110)
    assert d.stress_periods[0].flag=='SS'
    assert [int((layer==-1).sum()) for layer in b.ibound]==[830,0,830,0,43472]
    assert [int((layer==1).sum()) for layer in b.ibound]==[42642,43472,42642,43472,0]
    assert not np.any(b.ibound==0)
    assert b.ibound[0,0,0]==-1 and b.ibound[0,104,104]==1
    assert b.strt[3,104,104]==0
    assert b.hnoflo==-999.99

@pytest.mark.skipif(not (DIS.exists() and BAS.exists() and HEAD.exists()),reason='complete mm4 input set unavailable')
def test_mm4_last_heads():
    d=PmwinAdapter(ROOT).load(heads_path=HEAD)
    try:
        assert len(d.heads.time_axis)==1
        assert d.heads.time_axis.by_index(0).totim==180
        h=d.get_heads(0)
        for idx,val in { (0,104,104):149.34988403320312,
                        (2,104,104):149.13633728027344,
                        (4,104,104):123.30000305175781,
                        (0,0,0):160.1999969482422,
                        (0,93,108):149.30569458007812,
                        (2,106,100):149.22386169433594,
                        (3,104,104):136.21388244628906}.items():
            assert h[idx]==np.float32(val)
        assert h[0,92,103]==np.float32(-1e30)
        assert h[0,18,169]==np.float32(-1e30)
        assert [int((h[k]==np.float32(-1e30)).sum()) for k in range(5)]==[13,0,0,0,0]
        assert d.transform.cell_center(93,108)==(1085,1145)
        assert d.metadata.hdry==-1e30 and d.metadata.hnoflo==-999.99
    finally:d.close()
