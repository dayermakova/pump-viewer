"""Optional real mm4: PMWIN C -> binary B -> Δh D, never synthetic fallback.

NPZ assumption, NOT a generic NPZ standard: natural2-heads.npz contains
natural_heads shaped (5,208,209). No STRT substitution; check required key.
Baseline provided by PUMP_VIEWER_BASELINE; PMWIN_MM4_DIR points to directory
with discret.dat, bas.dat and last_heads.bin. Missing files => skip only.
"""
from pathlib import Path
import os
import numpy as np
import pytest
from pump_viewer.io.pmwin import PmwinAdapter
from pump_viewer.ui.model import load_baseline
from pump_viewer.analysis import BaselineMapping, DrawdownService, ScaleScanner


def test_real_mm4_day180():
    directory = os.environ.get('PMWIN_MM4_DIR')
    baseline_path = os.environ.get('PUMP_VIEWER_BASELINE')
    if not directory or not baseline_path:
        pytest.skip('set PMWIN_MM4_DIR and PUMP_VIEWER_BASELINE for real integration')
    root = Path(directory)
    required = [root/'discret.dat',root/'bas.dat',root/'last_heads.bin',Path(baseline_path)]
    if any(not p.is_file() for p in required):
        pytest.skip('real mm4 input(s) missing: '+', '.join(str(p) for p in required if not p.is_file()))
    with np.load(baseline_path,allow_pickle=False) as arrays:
        assert 'natural_heads' in arrays.files, f'NPZ lacks required natural_heads; keys={arrays.files}'
        assert arrays['natural_heads'].shape==(5,208,209)
    pump=PmwinAdapter(root).load(heads_path=root/'last_heads.bin')
    base=None
    try:
        base=load_baseline(pump,baseline_path)
        assert pump.grid.shape==(5,208,209)
        assert len(pump.heads.time_axis)==1
        assert pump.heads.time_axis.by_index(0).totim==180
        values=pump.get_heads(0)
        mapping=BaselineMapping(steady_baseline_index=0)
        delta=DrawdownService().calculate(pump,base,mapping,0)
        # Literal audit from docs/control_cells.md, 0-based indices.
        controls={
            (0,93,108):(149.30569458007812,6.577525495341973),
            (2,106,100):(149.22386169433594,5.842759002867211),
            (0,104,104):(149.34988403320312,6.151689677210612),
            (1,104,104):(149.24453735351562,5.9556365115182075),
            (2,104,104):(149.13633728027344,5.754266448695063),
            (3,104,104):(136.21388244628906,2.875934970832702),
            (4,104,104):(123.30000305175781,-3.051757815342171e-6),
            (0,0,0):(160.1999969482422,3.0517578011313162e-6),
        }
        for index,(head,dd) in controls.items():
            assert values[index]==np.float32(head)
            assert not np.ma.getmaskarray(delta)[index]
            assert float(delta[index])==pytest.approx(dd,abs=2e-12)
        for index in ((0,92,103),(0,18,169)):
            assert values[index]==np.float32(-1e30)
            assert np.ma.getmaskarray(delta)[index]
        assert sum(np.count_nonzero(values[0]==np.float32(-1e30)) for _ in [0])==13
        scale=ScaleScanner().scan(pump,base,mapping)
        assert scale.scanned_frames==1 and scale.valid_cell_count>0
        assert scale.vmin is not None and scale.vmax is not None
        assert scale.vmin <= 6.577525495341973 <= scale.vmax
    finally:
        if base is not None: base.close()
        pump.close()
