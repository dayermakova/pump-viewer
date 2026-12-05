"""RC1 A2 (9.6E): control cells of the V1 Stage 2 report re-checked on the real mm4 (days 1 / 90 / 180).

Reference values are copied literally from V1_stage2_report.md §3 ("Real mm4 validation"), printed
with 4 decimals; the tolerance is therefore half a unit of the 4th decimal. Real data only: the test
skips when PMWIN_MM4_DIR / PUMP_VIEWER_BASELINE are not set or the full 180-step heads are missing.
"""
import os
from pathlib import Path
import numpy as np
import pytest

# (layer, row, column) 1-based MODFLOW -> {day: (head, dh)}
STAGE2 = {
    (1, 87, 115): {1.0: (155.5119, 0.6228), 90.0: (154.1501, 1.9846), 180.0: (153.8043, 2.3303)},
    (1, 92, 109): {1.0: (150.8605, 5.0489), 90.0: (149.3098, 6.5996), 180.0: (149.2913, 6.6181)},
    (3, 107, 101): {1.0: (149.2953, 5.7713), 90.0: (149.2248, 5.8418), 180.0: (149.2239, 5.8428)},
}
TOL = 0.5e-4 + 1e-9          # values were rounded to 4 decimals in the report


def _open():
    d, b = os.environ.get('PMWIN_MM4_DIR'), os.environ.get('PUMP_VIEWER_BASELINE')
    if not d or not b:
        pytest.skip('set PMWIN_MM4_DIR and PUMP_VIEWER_BASELINE for the real mm4 check')
    if not (Path(d) / 'heads.dat').is_file() or not Path(b).is_file():
        pytest.skip('real mm4 heads.dat (180 steps) or baseline missing')
    from pump_viewer.ui.model import open_scenario
    return open_scenario(d, b)


def test_stage2_control_cells_days_1_90_180():
    from pump_viewer.ui.model import compute_bundle
    pump, base, mapping = _open()
    try:
        ax = pump.heads.time_axis
        if len(ax) != 180:
            pytest.skip(f'expected the full 180-step mm4 heads, found {len(ax)} steps')
        index = {float(ax.by_index(n).totim): n for n in range(len(ax))}
        for day in (1.0, 90.0, 180.0):
            b = compute_bundle(pump, base, mapping, index[day], 0, 0)
            heads, dh = np.asarray(b.heads, float), np.asarray(b.drawdown, float)
            for (lay, row, col), ref in STAGE2.items():
                k, i, j = lay - 1, row - 1, col - 1
                h_ref, dh_ref = ref[day]
                assert bool(np.asarray(b.valid_mask)[k, i, j])
                assert abs(heads[k, i, j] - h_ref) <= TOL, (lay, row, col, day, heads[k, i, j], h_ref)
                assert abs(dh[k, i, j] - dh_ref) <= TOL, (lay, row, col, day, dh[k, i, j], dh_ref)
    finally:
        base.close(); pump.close()
