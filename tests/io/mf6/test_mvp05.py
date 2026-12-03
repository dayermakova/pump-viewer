"""MVP-05: CLI transport dispatch, independent TOTIM and actual PNG/JSON exports."""
import json
import sys
import struct
from types import SimpleNamespace as NS

import numpy as np
import pytest

from pump_viewer.cli import main
from pump_viewer.io.mt3dms.model import IcbundMask, TransportComponent, TransportInventory
from tests.io.mt3dms.test_mt3dms import flow_dataset


@pytest.fixture
def plume(tmp_path, monkeypatch):
    """A synthetic MF6 UCN, with a different time axis from flow (1..6)."""
    from pump_viewer.ui import model
    flow = flow_dataset(tmp_path)
    flow.metadata.source_format = 'mf6'
    shape = flow.grid.shape
    times = (5., 50., 100.)
    path = tmp_path / 'solute.ucn'
    mask = np.ones(shape, dtype=int)
    mask[0, 0, 0] = 0
    with path.open('wb') as f:
        for step, time in enumerate(times, 1):
            frame = np.arange(np.prod(shape), dtype=float).reshape(shape) + time
            frame[0, 0, 0] = 1e30
            frame[0, 1, 1] = 0.
            for k, layer in enumerate(frame, 1):
                f.write(struct.pack('<iidd16siii', step, 1, time, time,
                                    b'CONCENTRATION'.ljust(16), shape[2], shape[1], k))
                f.write(layer.astype('<f8').tobytes())
    domain = IcbundMask(mask, str(tmp_path / 'solute.dis'), 'ok')
    component = TransportComponent('solute', 'solute (MF6 GWT)', str(path),
        units='model units (mass/volume)', mask=domain, cinact=1e30,
        metadata={'format': 'mf6-gwt', 'records': 3,
                  'tdis_times': {(i, 0): t for i, t in enumerate(times)}})
    flow.metadata.gwt_inventory = TransportInventory(str(tmp_path), [], [component], domain, [])
    monkeypatch.setattr(model, 'open_modflow_scenario', lambda *args: (flow, None, None))
    return flow, component


def command(tmp_path):
    return ['--modflow', str(tmp_path / 'mfsim.nam'), '--data', 'concentration']


def test_spatial_dispatch_uses_component_source(plume, tmp_path, monkeypatch):
    import pump_viewer.cli as cli
    from pump_viewer.ui import offscreen_export
    from pump_viewer.qc import field_validity
    seen = []
    def render(args, contour_step, *, dataset):
        assert args.totim == 50
        assert dataset.metadata.quantity == 'concentration'
        frame = dataset.get_heads(1)
        assert frame[1, 2, 3] == 73.
        assert not field_validity(dataset, frame).valid[0, 0, 0]
        assert args.section_layers == (0, 1)
        seen.append(dataset)
        return 0
    monkeypatch.setattr(offscreen_export, 'run', render)
    monkeypatch.setattr(cli, '_batch_section', render)
    assert main(command(tmp_path) + ['--totim', '50', '--export-map', 'map.png',
        '--export-3d', 'block.png', '--export-section', 'sec.png', '--section-row', '2',
        '--section-layers', '1', '2']) == 0
    assert len(seen) == 2 and seen[0] is seen[1]
    with pytest.raises(ValueError):
        seen[0].get_heads(1)  # closed by transport handler, not by each renderer


@pytest.mark.parametrize('bad', [
    ['--totim', '1'], ['--layer', '3'], ['--component', 'wrong'],
    ['--export-section', 'section.png'],
])
def test_invalid_spatial_request_is_not_success(plume, tmp_path, monkeypatch, bad):
    from pump_viewer.ui import offscreen_export
    monkeypatch.setattr(offscreen_export, 'run', lambda *a, **k: pytest.fail('must not render'))
    output = tmp_path / 'map.png'
    assert main(command(tmp_path) + ['--export-map', str(output)] + bad) == 2
    assert not output.exists()


@pytest.mark.parametrize('switch', ['--mode', '--data'])
def test_cli_gui_aliases(plume, tmp_path, monkeypatch, switch):
    from pump_viewer import transport_batch
    def launch(args, pump, base, mapping, component):
        assert component.id == 'solute'
        assert args.totim == 100
        assert args.layer == 2
        assert pump is plume[0]
        return 0
    monkeypatch.setattr(transport_batch, '_run_gui', launch)
    assert main(['--modflow', str(tmp_path / 'mfsim.nam'), switch, 'concentration',
                 '--component', 'solute', '--totim', '100', '--layer', '2']) == 0


def test_listing_does_not_open_gui(plume, tmp_path, monkeypatch, capsys):
    from pump_viewer import transport_batch
    monkeypatch.setattr(transport_batch, '_run_gui', lambda *a: pytest.fail('inventory must not open GUI'))
    assert main(['--modflow', str(tmp_path / 'mfsim.nam'), '--list-transport-components']) == 0
    assert 'component solute' in capsys.readouterr().out


@pytest.mark.parametrize('plot, expected', [
    (NS(render_window=NS(GetSize=lambda: (640, 480))), (640, 480)),
    (NS(window_size=(320, 240)), (320, 240)),
    (NS(render_window=None), None),
])
def test_render_window_size(plot, expected):
    from pump_viewer.ui.contours import render_window_size
    assert render_window_size(plot) == expected


@pytest.mark.parametrize('time, index', [(50, 1), (100, 2)])
def test_real_spatial_png_and_sidecars(plume, tmp_path, monkeypatch, request, time, index):
    pytest.importorskip('PySide6')
    pytest.importorskip('pyvista')
    pytest.importorskip('pytestqt')
    # The session QApplication is shared with later GUI tests. Its platform
    # cannot be changed by restoring an environment variable after creation.
    app = request.getfixturevalue('qapp')
    if sys.platform == 'darwin':
        assert app.platformName() == 'cocoa', 'Run macOS GUI tests with QT_QPA_PLATFORM=cocoa'
    out = tmp_path / f't{time}'
    files = [out / f'{kind}.png' for kind in ('map', 'block', 'section')]
    assert main(command(tmp_path) + ['--totim', str(time), '--layer', '1',
        '--export-map', str(files[0]), '--export-3d', str(files[1]),
        '--export-section', str(files[2]), '--section-row', '2']) == 0
    for path in files:
        assert path.stat().st_size > 1000
        assert path.read_bytes()[:8] == b'\x89PNG\r\n\x1a\n'
        meta = json.loads(path.with_suffix('.png.json').read_text())
        assert meta['data_mode'] == 'concentration'
        assert meta['quantity_units'] == 'model units (mass/volume)'
        assert meta['component_id'] == 'solute'
        assert meta['totim'] == time and meta['time_index'] == index
        assert meta['source_files'][-1].endswith('solute.ucn')
        assert meta['color_range'][0] <= meta['color_range'][1] < 1e30
    section = json.loads(files[2].with_suffix('.png.json').read_text())
    row = section['quality_statistics']['layers'][0]
    assert row['raw_concentration']['max'] == time + 7
    assert 'raw_head' not in row and 'below_bottom_head' not in row
