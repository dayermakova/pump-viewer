"""V1 stage 8: Export animation dialog + background worker process (CI fixture)."""
import json
from pathlib import Path

import pytest
from pump_viewer.io.pmwin import PmwinAdapter
from pump_viewer.ui.main_window import MainWindow
from tests.ui.test_particles_j_ui import fixture


def _window(qtbot, tmp_path):
    project = fixture(tmp_path)
    w = MainWindow(PmwinAdapter(project).load()); qtbot.addWidget(w); w.show()
    qtbot.waitUntil(lambda: w.bundle is not None and w._head_ranges is not None, timeout=20000)
    w.source_args = dict(pmwin=str(project), modflow=None, baseline=None)
    return w


def test_dialog_spec_frozen_and_mp4_gate(qtbot, tmp_path):
    w = _window(qtbot, tmp_path)
    panel = w.animation_panel
    assert panel.export.text() == 'Export animation...'
    dlg = panel.open_export()
    assert dlg.isVisible() and dlg.windowTitle() == 'Export animation'
    w.ve_spin.setValue(7.0); w._change_cut(False)
    dlg.fmt.setCurrentIndex(2); dlg.duration.setValue(1.0); dlg.fps.setCurrentIndex(0)
    dlg.output.setText(str(tmp_path / 'seq'))
    spec = dlg.build_spec()
    assert spec.ve == 7.0 and not spec.cutaway and spec.n_frames == 15 and spec.preset == 'presentation'
    assert spec.block_opacity == pytest.approx(0.30) and spec.mode == 'head'
    assert spec.camera_start is not None and len(spec.camera_start) == 3
    assert '15 frames' in dlg.info.text()
    # single saved step: model time off -> camera only
    dlg.ch_model.setChecked(False); dlg.ch_camera.setChecked(False); dlg.ch_particles.setChecked(False)
    assert 'at least one animated channel' in dlg.info.text() and not dlg.export_btn.isEnabled()
    dlg.ch_camera.setChecked(True)
    assert dlg.export_btn.isEnabled()
    # particles need the explicit frozen reference; travel time + model time is refused
    dlg.ch_particles.setChecked(True)
    assert 'Reference' not in dlg.info.text() or 'TOTIM 12' in dlg.info.text()
    # MP4 gate: no FFmpeg -> MP4 item disabled, format falls back, nothing downloaded
    dlg.fmt.setCurrentIndex(0)
    dlg.set_mp4_available(False, 'FFmpeg not found — MP4 disabled; use GIF or PNG sequence')
    assert not dlg.fmt.model().item(0).isEnabled() and dlg.fmt.currentData() == 'png'
    assert 'GIF or PNG' in dlg.encoder.text()
    dlg.close()


def test_worker_export_and_cancel(qtbot, tmp_path):
    w = _window(qtbot, tmp_path)
    dlg = w.animation_panel.open_export()
    dlg.view.setCurrentIndex(1); dlg.fmt.setCurrentIndex(2); dlg.resolution.setCurrentIndex(0)
    dlg.fps.setCurrentIndex(0); dlg.duration.setValue(0.4)
    dlg.ch_model.setChecked(False); dlg.ch_camera.setChecked(True); dlg.ch_particles.setChecked(False)
    out = tmp_path / 'gui_seq'; dlg.output.setText(str(out))
    seen = []
    dlg.worker.progress.connect(seen.append)
    dlg.start_export()
    frozen = dlg.frozen_spec
    w.ve_spin.setValue(3.0)                                # GUI change after launch: must not leak
    qtbot.waitUntil(lambda: dlg.worker.result is not None and not dlg.worker.running, timeout=120000)
    assert dlg.worker.result == 'completed', dlg.status.text()
    assert len(list(out.glob('frame_*.png'))) == 6
    man = json.loads((out / 'manifest.json').read_text())
    assert man['geometry']['ve'] == frozen.ve != 3.0
    assert any(p.get('frame') == 6 for p in seen) and dlg.bar.value() == 6
    assert 'Done' in dlg.status.text()
    # cancel a longer export: nothing under the final name, partial removed
    dlg.duration.setValue(20.0); dlg.resolution.setCurrentIndex(1)
    out2 = tmp_path / 'gui_cancel'; dlg.output.setText(str(out2))
    seen.clear()
    dlg.start_export()
    qtbot.waitUntil(lambda: any(p.get('frame', 0) >= 2 for p in seen), timeout=120000)
    dlg.cancel_btn.click()
    qtbot.waitUntil(lambda: not dlg.worker.running, timeout=60000)
    assert dlg.worker.result == 'cancelled' and 'Cancelled' in dlg.status.text()
    assert not out2.exists() and not Path(str(out2) + '.partial').exists()
    w.close()
