"""Regression for PyVista 0.49 ScalarBars (keys/__getitem__, no get)."""
from types import SimpleNamespace
from pump_viewer.ui.main_window import MainWindow


class FakeTextProperty:
    def __init__(self, fail=False):
        self.fail = fail
        self.font_path = None
    def SetColor(self, *_args):
        if self.fail:
            raise RuntimeError('OpenGL text unavailable')
    def SetFontFamilyToFile(self):
        pass
    def SetFontFile(self, path):
        self.font_path = path


class FakeBar:
    def __init__(self, fail=False):
        self.title = FakeTextProperty(fail)
        self.labels = FakeTextProperty(fail)
    def GetTitleTextProperty(self):
        return self.title
    def GetLabelTextProperty(self):
        return self.labels


class FakeScalarBars:
    """Real PyVista 0.49 exposes keys and index access, but no .get()."""
    def __init__(self):
        self.bars = {'old': FakeBar()}
    def keys(self):
        return self.bars.keys()
    def __getitem__(self, key):
        return self.bars[key]


class FakePlot:
    def __init__(self, fail=False):
        self.scalar_bars = FakeScalarBars()
        self.actors = {'map': SimpleNamespace(mapper=object())}
        self.fail = fail
        self.created = None
    def remove_scalar_bar(self, title):
        del self.scalar_bars.bars[title]
    def add_scalar_bar(self, **kwargs):
        self.created = FakeBar(self.fail)
        self.scalar_bars.bars[kwargs['title']] = self.created
        return self.created


class Harness:
    _configure_scalar_bar_font = MainWindow._configure_scalar_bar_font
    _set_scalar_titles = MainWindow._set_scalar_titles
    def __init__(self, *, failing_font=False):
        self.state = SimpleNamespace(data_mode='head')
        self._scalar_title = None
        self._cyr_font = '/some/existing/font.ttf'
        self.map_plot = FakePlot(failing_font)
        self.block_plot = FakePlot(failing_font)
        self.block_actors = [SimpleNamespace(mapper=object())]


def test_049_scalar_bars_no_get_is_supported():
    h = Harness()
    h._set_scalar_titles(force=True)
    assert h._scalar_title == 'Head, m'
    assert list(h.map_plot.scalar_bars.keys()) == ['Head, m']
    assert h.map_plot.created.title.font_path == h._cyr_font
    assert h.block_plot.created.labels.font_path == h._cyr_font
    h.state.data_mode = 'drawdown'
    h._set_scalar_titles()
    assert list(h.map_plot.scalar_bars.keys()) == ['Δh, m']


def test_vtk_font_failure_is_logged_and_nonfatal(caplog):
    h = Harness(failing_font=True)
    h._set_scalar_titles(force=True)
    assert h._scalar_title == 'Head, m'
    assert 'Could not set scalar bar font' in caplog.text
