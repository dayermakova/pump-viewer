from pump_viewer.ui import main_window


def test_main_window_prefers_bundled_font(monkeypatch):
    monkeypatch.setattr(main_window, "bundled_cyrillic_font", lambda: "/bundle/DejaVuSans.ttf")
    assert main_window.detect_cyrillic_font() == "/bundle/DejaVuSans.ttf"


def test_qt_registers_bundled_font_for_qpainter(qtbot):
    from pathlib import Path
    from pump_viewer.ui.main_window import MainWindow

    font = Path(__file__).resolve().parents[2] / "assets" / "fonts" / "DejaVuSans.ttf"
    win = MainWindow()
    qtbot.addWidget(win)
    family = win._register_cyrillic_font(str(font))
    assert family
    win.close()
