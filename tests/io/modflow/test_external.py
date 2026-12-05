from pump_viewer.io.modflow import load_modflow_project, LegacyModflowError
import pytest


def test_missing_open_close(synthetic):
    nam = synthetic()
    dis = nam.with_suffix('.dis')
    with dis.open('a') as f:
        f.write('\nOPEN/CLOSE ghost.dat\n')
    with pytest.raises(LegacyModflowError, match='ghost.dat'):
        load_modflow_project(nam)
