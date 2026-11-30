from types import SimpleNamespace
import numpy as np
from pump_viewer.io.pmwin.porosity import read_effective_porosity, DEFAULT_POROSITY


def test_effective_porosity_text_and_fallback(tmp_path):
    grid = SimpleNamespace(shape=(2,2,3))
    ibound = np.ones(grid.shape, dtype=int)
    assert read_effective_porosity(tmp_path, grid, ibound)[0] is None
    assert DEFAULT_POROSITY == .25
    native = tmp_path / 'model.POR'
    native.write_bytes(b'\x00\xff\x90')
    assert read_effective_porosity(tmp_path, grid, ibound)[0] is None
    path = tmp_path / 'effective_porosity.dat'
    path.write_text('3 2\n.1 .2 .3\n.4 .5 .6\n3 2\n.6 .5 .4\n.3 .2 .1\n')
    field, source, used = read_effective_porosity(tmp_path, grid, ibound)
    assert field.shape == grid.shape
    assert np.allclose(field[0,0], [.1,.2,.3])
    assert field[1,1,2] == .1
    assert used == path and path.name in source
    assert not field.flags.writeable
    path.write_text('0.32\n')
    assert np.allclose(read_effective_porosity(tmp_path, grid, ibound)[0], .32)
    path.write_text('1.4\n')
    assert read_effective_porosity(tmp_path, grid, ibound)[0] is None
