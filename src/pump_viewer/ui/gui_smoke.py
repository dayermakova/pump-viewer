"""Platform GUI smoke test (V1 stage 9.6C), run by CI on the *frozen* distribution.

``PumpViewer --pmwin DIR [--baseline NPZ] --gui-smoke report.json`` opens the real main window on the
native Qt platform plugin (no offscreen substitution), waits for the first frame, saves a screenshot,
optionally runs one GUI animation export through the background worker and cancels it while measuring
that the event loop keeps running, then closes the window and quits. Every step is recorded in the
JSON report; a step that could not run is reported as such, never as a pass.
"""
from __future__ import annotations

import json
import os
import platform
import sys
import time
from pathlib import Path


def run(app, window, report_path, *, timeout=180.0, export_cancel=True, extra_dialogs=False):
    from PySide6.QtCore import QTimer
    from PySide6.QtGui import QGuiApplication
    from pump_viewer import __version__
    report_path = Path(report_path)
    rep = dict(version=__version__, frozen=bool(getattr(sys, 'frozen', False)),
               qt_platform=QGuiApplication.platformName(), os=platform.platform(),
               machine=platform.machine(), steps={})
    t0 = time.perf_counter()
    state = dict(phase='load', ticks=[], export_t0=None, done=False)

    def step(name, ok, **info):
        rep['steps'][name] = dict(result='PASS' if ok else 'FAIL', **info)

    def finish(code=None):
        if state['done']:
            return
        state['done'] = True
        try:
            window.close()
            step('close_window', not window.isVisible())
        except Exception as exc:                                   # pragma: no cover
            step('close_window', False, error=repr(exc))
        rep['seconds'] = round(time.perf_counter() - t0, 2)
        rep['result'] = 'PASS' if all(s['result'] == 'PASS' for s in rep['steps'].values()) else 'FAIL'
        report_path.write_text(json.dumps(rep, indent=1, ensure_ascii=False), encoding='utf-8')
        app.quit()

    def tick():
        state['ticks'].append(time.perf_counter())

    def poll():
        if state['done']:
            return
        el = time.perf_counter() - t0
        if el > timeout:
            step(state['phase'], False, error=f'timed out after {timeout:g} s')
            return finish()
        if state['phase'] == 'load':
            if (window.bundle is None or getattr(window, '_display_clim', 1) is None
                    or getattr(window, '_head_scale_pending', False)):
                return                                   # wait for the first complete frame + scale
            shot = report_path.with_suffix('.png')
            ok = window.grab().save(str(shot))
            step('gui_start', window.isVisible() and ok, seconds=round(el, 2),
                 window=[window.width(), window.height()], screenshot=shot.name,
                 time_index=int(window.bundle.time_index), title=window.windowTitle())
            step('about_version', __version__ in window.about_text())
            if extra_dialogs:
                state['phase']='dialogs'  # prevent reentrant polling while showing child
                dialog = None
                try:
                    from .animation_export_dialog import AnimationExportDialog
                    dialog = AnimationExportDialog(window, window.animation_panel, probe=False)
                    dialog.show(); app.processEvents()
                    screenshot = report_path.with_name(report_path.stem + '-animation.png')
                    step('animation_dialog', dialog.isVisible() and dialog.grab().save(str(screenshot)), screenshot=screenshot.name)
                except Exception as exc:
                    step('animation_dialog', False, error=repr(exc))
                finally:
                    if dialog is not None:
                        dialog.close(); dialog.deleteLater()
            if not export_cancel:
                return finish()
            start_export()
        elif state['phase'] == 'export':
            w = state['worker']
            if w.running and state['cancel_at'] is None and state['frames'] >= 2:
                state['cancel_at'] = time.perf_counter(); w.cancel()
            if not w.running and w.result is not None:
                gaps = [b - a for a, b in zip(state['ticks'], state['ticks'][1:])]
                out = Path(state['spec'].output)
                leftovers = sorted(p.name for p in out.parent.iterdir() if 'partial' in p.name or
                                   p.name.startswith('pv_gif_'))
                prev_ok = state['prev'].read_bytes() == b'previous-export' if state['prev'] else True
                step('gui_export_cancel', w.result == 'cancelled' and not leftovers and prev_ok,
                     worker_result=w.result, frames_before_cancel=state['frames'],
                     cancel_to_exit_s=round(time.perf_counter() - (state['cancel_at'] or time.perf_counter()), 2),
                     max_event_loop_gap_s=round(max(gaps), 3) if gaps else None,
                     leftovers=leftovers, previous_file_intact=prev_ok)
                step('gui_responsive_during_export', bool(gaps) and max(gaps) < 2.0,
                     timer_ticks=len(state['ticks']))
                return finish()

    def start_export():
        from pump_viewer.animation.export_spec import ExportSpec
        from .animation_export_worker import AnimationExportWorker
        src = getattr(window, 'source_args', None) or {}
        if not (src.get('pmwin') or src.get('modflow')):
            rep['steps']['gui_export_cancel'] = dict(result='NOT RUN', reason='no model path')
            return finish()
        out_dir = report_path.parent
        prev = out_dir / 'gui_cancel.gif'
        prev.write_bytes(b'previous-export')                 # re-export onto an existing path
        n = len(window.pump.heads.time_axis)
        spec = ExportSpec(output=str(prev), view='combined', fmt='gif', width=1280, height=720, fps=15,
                          duration=20.0, mode='head', model_time=True, start_index=0, end_index=n - 1)
        w = AnimationExportWorker(window)
        state.update(phase='export', worker=w, spec=spec, prev=prev, frames=0, cancel_at=None)
        w.progress.connect(lambda p: state.__setitem__('frames', int(p.get('frame', 0) or 0)))
        w.start(spec, src)

    ticker = QTimer(window); ticker.setInterval(50); ticker.timeout.connect(tick); ticker.start()
    poller = QTimer(window); poller.setInterval(100); poller.timeout.connect(poll); poller.start()
    window.show()
    app.exec()
    return 0 if rep.get('result') == 'PASS' else 5
