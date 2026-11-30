"""V1 stage 9.6A GUI: RC-01 legend band, RC-02 Fit section, RC-03 particle label."""
import pytest
from pump_viewer.ui.main_window import LEGEND_BAND
from tests.ui.test_v1_stage9_4 import _window


def _inside_band(plot):
    band = plot._pv_legend_band
    bars = list(plot.scalar_bars.values())
    return bars and all(band.HasViewProp(b) and not plot.renderer.HasViewProp(b) for b in bars)


def test_rc01_colour_bar_has_own_band_at_any_zoom(qtbot, tmp_path):
    w = _window(qtbot, tmp_path)
    for plot in (w.map_plot, w.block_plot):
        f = plot._pv_legend_band.GetViewport()[3]
        assert LEGEND_BAND <= f <= 0.35
        assert plot.renderer.GetViewport() == pytest.approx((0.0, f, 1.0, 1.0))
        assert plot._pv_legend_band.GetViewport() == pytest.approx((0.0, 0.0, 1.0, f))
        assert _inside_band(plot)
    w.map_plot.camera.Zoom(4.0); w.map_plot.render()             # zoom: data stays in its viewport
    assert _inside_band(w.map_plot)
    w.data_mode.setCurrentIndex(1) if hasattr(w, 'data_mode') else None
    w._set_scalar_titles(force=True)                            # title change re-creates the bar in the band
    assert _inside_band(w.map_plot) and _inside_band(w.block_plot)
    w.close()


def test_rc02_fit_section_shows_axis_and_legend(qtbot, tmp_path):
    w = _window(qtbot, tmp_path)
    w.resize(1280, 720); qtbot.wait(50)
    w.fit_section(); qtbot.wait(100)
    sa = w.section_dock.widget()
    canvas = w.section_panel.canvas
    assert canvas.height() >= canvas.minimumHeight()
    # the whole canvas is visible in the scroll viewport (no clipped distance axis / legend)
    top = canvas.mapTo(sa.widget(), canvas.rect().topLeft()).y() - sa.verticalScrollBar().value()
    assert top >= 0 and top + canvas.height() <= sa.viewport().height() + 1
    assert w.section_panel.fit_button.text() == 'Fit section'
    w.close()


def test_rc03_gui_label_counts(qtbot, tmp_path):
    w = _window(qtbot, tmp_path)
    ctl = w.animation
    ctl.start_particles(count=20, style='presentation')
    text = ctl.label()
    assert 'drawable pathlines' in text and 'seeds (' in text
    ctl.stop_particles(); w.close()
