"""Day 180 literal audit: natural background, NOT layer-four STRT=0."""

import numpy as np
from pump_viewer.analysis import BaselineMapping, DrawdownService, ScaleScanner


def test_mm4_control_values(make_dataset):
    shape = (5, 208, 209)
    natural = np.full(shape, 150., np.float64)
    pumping = np.full(shape, 150., np.float32)
    ibound = np.ones(shape, int)
    cells = [
        ((0,93,108),155.8832200754201,149.30569458007812,6.577525495341973,1),
        ((2,106,100),155.06662069720315,149.22386169433594,5.842759002867211,1),
        ((0,104,104),155.50157371041374,149.34988403320312,6.151689677210612,1),
        ((1,104,104),155.20017386503383,149.24453735351562,5.9556365115182075,1),
        ((2,104,104),154.8906037289685,149.13633728027344,5.754266448695063,1),
        ((3,104,104),139.08981741712176,136.21388244628906,2.875934970832702,1),
        ((4,104,104),123.3,123.30000305175781,-3.051757815342171e-6,-1),
        ((0,0,0),160.2,160.1999969482422,3.0517578011313162e-6,-1),
    ]
    for idx, b, p, expected, boundary in cells:
        natural[idx] = b
        pumping[idx] = np.float32(p)
        ibound[idx] = boundary
    for idx in ((0,92,103),(0,18,169)):
        natural[idx] = 155.
        pumping[idx] = np.float32(-1e30)
    base = make_dataset(natural[None], ibound=ibound)
    pump = make_dataset(pumping[None], ibound=ibound)
    result = DrawdownService().calculate(pump, base, BaselineMapping({0:0}), 0)
    for idx, b, p, expected, boundary in cells:
        assert not result.mask[idx]
        assert abs(result[idx] - expected) < 1e-12
        assert result[idx] == b - float(np.float32(p))
    for idx in ((0,92,103),(0,18,169)):
        assert result.mask[idx]
    assert result[3,104,104] > 0  # natural 139.0898, never STRT=0
    scan = ScaleScanner().scan(pump,base,BaselineMapping({0:0}))
    assert scan.valid_cell_count == np.prod(shape)-2
    assert scan.minimum < 0
    assert scan.maximum == 6.577525495341973
