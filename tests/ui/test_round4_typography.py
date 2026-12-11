"""Round-4 regression checks for typography and scalar legend.

Qt widgets require pytest-qt on the host; these tests do not need synthetic files.
"""
from types import SimpleNamespace
from pump_viewer.ui.main_window import MainWindow


class TextProperty:
    def __init__(self):
        self.family = None
        self.file = None

    def SetColor(self, *_args):
        pass

    def SetFontFamily(self, family):
        self.family = family

    def SetFontFile(self, path):
        self.file = path


class ScalarActor:
    def __init__(self):
        self.title = TextProperty()
        self.label = TextProperty()

    def GetTitleTextProperty(self):
        return self.title

    def GetLabelTextProperty(self):
        return self.label


def test_round4_vtk_font_family_uses_supported_api(qtbot):
    win = MainWindow()
    qtbot.addWidget(win)
    win._cyr_font = '/virtual/DejaVuSans.ttf'
    actor = ScalarActor()
    win._configure_scalar_bar_font(actor, 'Напор, м')
    assert actor.title.family == 4
    assert actor.label.family == 4
    assert actor.title.file == '/virtual/DejaVuSans.ttf'
    win.close()


def test_round4_scale_caption_russian(qtbot):
    win = MainWindow()
    qtbot.addWidget(win)
    assert win._scale_scope_text() == 'per layer, all saved times'
    from dataclasses import replace
    win.state = replace(win.state, data_mode='drawdown', drawdown_scale_mode='layer')
    assert win._scale_scope_text() == 'per layer, exact'
    win.state = replace(win.state, drawdown_scale_mode='global', drawdown_percentile=99.5)
    assert win._scale_scope_text() == 'global, robust 99.5%'
    win.close()


def test_round4_model_name_from_namefile(qtbot, tmp_path):
    win = MainWindow()
    qtbot.addWidget(win)
    (tmp_path / 'synthetic.nam').write_text('')
    (tmp_path / 'discret.dat').write_text('')
    win.pump = SimpleNamespace(metadata=SimpleNamespace(name='data', source_files=(str(tmp_path / 'discret.dat'),)))
    assert win._model_display_name() == 'synthetic'
    win.pump = None  # closeEvent only closes actual ModelDataset
    win.close()
