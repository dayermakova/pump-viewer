from pathlib import Path
import os
import numpy as np
import pytest
from pump_viewer.core import TimeUnit
from pump_viewer.io.modflow import ModflowBinaryHeadSource


MM4 = Path(os.environ['PMWIN_MM4_DIR']) / 'last_heads.bin' if os.environ.get('PMWIN_MM4_DIR') else Path('__mm4_external_data_not_configured__')


@pytest.mark.skipif(not MM4.is_file(), reason='optional mm4 file unavailable')
def test_mm4_day180_reference():
    assert MM4.stat().st_size == 869660
    with ModflowBinaryHeadSource(MM4, nlay=5, nrow=208, ncol=209,
                                 time_unit=TimeUnit.DAYS) as source:
        assert (source.index.format.precision, source.index.format.endian,
                source.index.format.markers) == ('single', 'little', 'none')
        assert len(source.index.records) == 5
        assert len(source.time_axis) == 1
        assert [(r.raw_kstp, r.raw_kper, r.pertim, r.totim, r.raw_ilay)
                for r in source.index.records] == [(180, 1, 180., 180., k) for k in range(1, 6)]
        assert source.read_layer(0, 0)[104, 104] == np.float32(149.34988403320312)
        assert source.read_layer(0, 0)[0, 0] == np.float32(160.1999969482422)
        assert source.read_layer(0, 4)[104, 104] == np.float32(123.30000305175781)
        assert source.read_layer(0, 0)[92, 103] == np.float32(-1e30)
        assert source.read_layer(0, 0)[18, 169] == np.float32(-1e30)
