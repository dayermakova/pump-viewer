"""K acceptance checks runnable even without Qt/VTK."""
from pathlib import Path
from types import SimpleNamespace
import re
import tomllib
import numpy as np
import pytest
from pump_viewer.cli import main
from pump_viewer.ui.view_defaults import default_vertical_exaggeration

ROOT = Path(__file__).resolve().parents[2]
CYRILLIC = re.compile(r'[\u0400-\u052f]')


def test_english_application_source_and_cli_help(capsys):
    for path in (ROOT / 'src/pump_viewer').rglob('*.py'):
        assert not CYRILLIC.search(path.read_text(encoding='utf-8')), str(path)
    with pytest.raises(SystemExit) as exc:
        main(['--help'])
    assert exc.value.code == 0
    help_text = capsys.readouterr().out
    assert not CYRILLIC.search(help_text)
    assert '--export-3d' in help_text
    assert '--block-scale' in help_text


def test_release_version():
    project = tomllib.loads((ROOT / 'pyproject.toml').read_text(encoding='utf-8'))
    assert project['project']['version'] == '0.10.0'
    from pump_viewer import __version__
    assert __version__ == '0.10.0'


def test_thin_model_default_vertical_exaggeration():
    g = SimpleNamespace(delr=np.full(209,10.), delc=np.full(208,10.),
                        top=np.array([150.]), botm=np.array([110.]))
    ve = default_vertical_exaggeration(g)
    assert ve == 20.0


def test_cli_version_flag(capsys):
    with pytest.raises(SystemExit) as exc:
        main(['--version'])
    assert exc.value.code == 0
    assert capsys.readouterr().out.strip() == 'pump-viewer 0.10.0 beta'


def test_block_colour_scale_defaults_to_map_range():
    from pump_viewer.ui.view_defaults import choose_block_color_range
    map_range = (0.0, 18.41)
    full_range = (-5.0, 139.38)
    assert choose_block_color_range(map_range, full_range) == map_range
    assert choose_block_color_range(map_range, full_range, scope='full') == full_range
    assert choose_block_color_range(map_range, None, scope='full') == map_range


def test_particle_batch_porosity_uses_assumed_default_when_missing():
    from types import SimpleNamespace
    from pump_viewer.ui.particle_batch import resolve_porosity
    metadata = SimpleNamespace(effective_porosity=None, porosity_source='No effective-porosity file found')
    value, origin = resolve_porosity(SimpleNamespace(metadata=metadata))
    assert value == 0.25
    assert 'assumed default' in origin

def test_particle_batch_porosity_prefers_project_field():
    from types import SimpleNamespace
    from pump_viewer.ui.particle_batch import resolve_porosity
    field = np.full((1, 2, 2), 0.31)
    metadata = SimpleNamespace(effective_porosity=field, porosity_source='PMWIN porosity export')
    value, origin = resolve_porosity(SimpleNamespace(metadata=metadata))
    assert value is field
    assert origin == 'PMWIN porosity export'

def test_particle_batch_porosity_cli_override():
    from types import SimpleNamespace
    from pump_viewer.ui.particle_batch import resolve_porosity
    metadata = SimpleNamespace(effective_porosity=None, porosity_source=None)
    assert resolve_porosity(SimpleNamespace(metadata=metadata), 0.28) == (0.28, 'command-line override')

def test_offscreen_map_cli_route_does_not_require_qt(monkeypatch, tmp_path):
    from pump_viewer.ui import offscreen_export
    calls = []
    monkeypatch.setattr(offscreen_export, 'run', lambda args, contour_step=None: calls.append(args.export_map) or 0)
    result = main(['--modflow', 'dummy.nam', '--export-map', str(tmp_path/'map.png')])
    assert result == 0
    assert calls == [str(tmp_path/'map.png')]

def test_particle_drawdown_mode_is_accepted_with_baseline(monkeypatch, tmp_path):
    from pump_viewer.ui import particle_batch
    calls = []
    monkeypatch.setattr(particle_batch, 'run', lambda args: calls.append(args.mode) or 0)
    result = main(['--pmwin', 'dummy', '--baseline', 'natural.npz', '--mode', 'drawdown',
                   '--export-particles', str(tmp_path/'particles.png')])
    assert result == 0
    assert calls == ['drawdown']


def test_named_vtk_text_actor_is_replaced_not_stacked():
    from pump_viewer.ui.vtk_text import replace_plot_text

    class FakePlot:
        def __init__(self):
            self.actors = {}
        def remove_actor(self, name, **kwargs):
            self.actors.pop(name, None)
        def add_text(self, text, **kwargs):
            self.actors[kwargs['name']] = text
            return text

    plot = FakePlot()
    replace_plot_text(plot, 'Map L1 Head', name='map_banner')
    replace_plot_text(plot, 'Map L1 Drawdown', name='map_banner')
    assert plot.actors == {'map_banner': 'Map L1 Drawdown'}

def test_optional_solver_skip_message_is_english():
    path = ROOT / 'tests/io/modflow/test_solver_optional.py'
    source = path.read_text(encoding='utf-8')
    assert not CYRILLIC.search(source)
    assert 'is not installed on PATH' in source


def test_drawdown_scan_keeps_exact_range_for_full_3d_option():
    from pump_viewer.core import (ArrayHeadSource, BoundaryConditions, GridTransform,
        ModelDataset, ModelMetadata, StructuredGrid, TimeAxis, TimePoint, TimeUnit)
    from pump_viewer.analysis import BaselineMapping
    from pump_viewer.ui.drawdown_scale import scan_drawdown_ranges

    grid = StructuredGrid(1, 1, 4, np.full(4, 10.0), np.array([10.0]),
        np.full((1, 4), 100.0), np.full((1, 1, 4), 0.0))
    transform = GridTransform(grid)
    boundaries = BoundaryConditions(np.ones(grid.shape, dtype=int))
    axis = TimeAxis((TimePoint(0, 0, 1.0, 1.0, 0),), TimeUnit.DAYS)
    meta = ModelMetadata('synthetic', 'synthetic', 'm', TimeUnit.DAYS,
                         hdry=-1e30, hnoflo=-999.99)
    pump_heads = np.array([[[[99.0, 95.0, 90.0, 80.0]]]])
    base_heads = np.full((1, 1, 1, 4), 100.0)
    pump = ModelDataset(grid, transform, boundaries, ArrayHeadSource(pump_heads, axis), meta)
    base = ModelDataset(grid, transform, boundaries, ArrayHeadSource(base_heads, axis), meta)
    try:
        ranges = scan_drawdown_ranges(pump, base, BaselineMapping(steady_baseline_index=0), percentile=50.0)
        assert ranges.global_range is not None and ranges.exact_global_range is not None
        assert ranges.exact_global_range == (1.0, 20.0)
        assert ranges.global_range[0] > ranges.exact_global_range[0]
        assert ranges.global_range[1] < ranges.exact_global_range[1]
    finally:
        pump.close()
        base.close()


def test_offscreen_contours_draw_numeric_labels_at_segment_midpoints(monkeypatch):
    import sys
    from pump_viewer.ui import offscreen_export

    segments = [
        (0.5, np.array([[[1., 2.], [3., 2.]], [[4., 5.], [10., 5.]]])),
        (1.0, np.array([[[5., 6.], [7., 8.]]])),
    ]
    monkeypatch.setattr(offscreen_export, 'contour_segments', lambda *a: iter(segments))
    monkeypatch.setitem(sys.modules, 'pyvista', SimpleNamespace(
        PolyData=lambda points, lines: (points, lines)))
    calls = {}
    plot = SimpleNamespace(
        add_mesh=lambda mesh, **kw: calls.update(mesh=(mesh, kw)),
        add_point_labels=lambda points, labels, **kw: calls.update(labels=(points, labels, kw)))
    offscreen_export._add_contours(plot, None, None, None, .5)
    assert calls['mesh'][1]['name'] == 'contours'
    points, labels, options = calls['labels']
    np.testing.assert_allclose(points, [[7., 5., .2], [6., 7., .2]])
    assert labels == ['0.5', '1']
    assert options['name'] == 'contour_labels'
    assert options['always_visible'] and not options['show_points']


def test_map_contour_labels_sample_large_level_sets():
    from pump_viewer.ui.contours import add_contour_labels
    calls = []
    plot = SimpleNamespace(add_point_labels=lambda *a, **kw: calls.append((a, kw)))
    add_contour_labels(plot, [], [])
    assert not calls
    points = np.column_stack((np.arange(100), np.zeros(100), np.full(100,.2)))
    add_contour_labels(plot, points, [str(i) for i in range(100)])
    (selected, labels), options = calls[0]
    assert len(selected) == len(labels) == 35
    assert labels[0] == '0' and labels[-1] == '99'
    assert labels == [str(int(p[0])) for p in selected]
    assert options['always_visible']


def test_cli_passes_initial_mode_layer_saved_time_to_window(monkeypatch):
    """Exercise the interactive CLI route without requiring a Qt installation."""
    import sys
    from pump_viewer.ui import model
    calls = []
    axis = [1., 4., 180.]
    time_axis = type('Axis', (), {
        '__len__': lambda self: len(axis),
        'by_index': lambda self, i: SimpleNamespace(totim=axis[i])})()
    pump = SimpleNamespace(grid=SimpleNamespace(nlay=5),
                           heads=SimpleNamespace(time_axis=time_axis))
    base, mapping = object(), object()
    monkeypatch.setattr(model, 'open_scenario', lambda *args: (pump, base, mapping))
    app = SimpleNamespace(exec=lambda: 0)
    qt = SimpleNamespace(instance=lambda: app)
    monkeypatch.setitem(sys.modules, 'PySide6.QtWidgets', SimpleNamespace(QApplication=qt))
    monkeypatch.setitem(sys.modules, 'PySide6.QtCore', SimpleNamespace(QTimer=object()))
    monkeypatch.setitem(sys.modules, 'pyvista', SimpleNamespace(OFF_SCREEN=False))

    def window(*args, **kwargs):
        calls.append((args, kwargs))
        return SimpleNamespace(show=lambda: calls.append('show'))

    monkeypatch.setitem(sys.modules, 'pump_viewer.ui.main_window', SimpleNamespace(MainWindow=window))
    assert main(['--pmwin', 'fixture', '--baseline', 'fixture.npz',
                 '--mode', 'drawdown', '--layer', '3', '--totim', '180']) == 0
    assert calls == [((pump, base, mapping), dict(initial_mode='drawdown',
                      initial_layer=2, initial_time_index=2)), 'show']
