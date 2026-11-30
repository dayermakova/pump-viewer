import pytest
from pump_viewer.io.modflow import load_modflow_project, LegacyModflowError


def test_missing_heads(synthetic):
    nam = synthetic()
    (nam.parent / 'fixture.hds').unlink()
    with pytest.raises(LegacyModflowError, match='HDS'):
        load_modflow_project(nam)


def test_truncated_heads(synthetic):
    nam = synthetic()
    file = nam.parent / 'fixture.hds'
    file.write_bytes(file.read_bytes()[:-9])
    with pytest.raises(LegacyModflowError, match='HDS|incomplete'):
        load_modflow_project(nam)


@pytest.mark.parametrize('lenuni', [1, 3])
def test_other_units(synthetic, lenuni):
    with pytest.raises(LegacyModflowError, match='LENUNI'):
        load_modflow_project(synthetic(lenuni=lenuni))


def test_quasi_3d(synthetic):
    nam = synthetic(laycbd=1)

    # Validate the fixture independently of the application adapter: FloPy
    # must actually read a nonzero confining-bed flag from the written DIS.
    import flopy
    loaded = flopy.modflow.Modflow.load(
        nam.name, model_ws=str(nam.parent), version='mf2005',
        check=False, forgive=False, verbose=False,
    )
    dis = loaded.get_package('DIS')
    assert dis is not None
    assert dis.nlay == 2
    assert dis.laycbd.array.tolist() == [1, 0]
    assert dis.botm.array.shape == (3, 2, 3)

    with pytest.raises(LegacyModflowError, match='LAYCBD'):
        load_modflow_project(nam)
