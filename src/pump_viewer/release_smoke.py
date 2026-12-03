"""Local candidate smoke, available in source and frozen applications."""
from __future__ import annotations
import argparse
import importlib
import json
from pathlib import Path
import sys

COMMANDS = ('comparison_cli', 'calibration_cli', 'zonebudget_cli', 'disv_cli',
            'modpath_cli', 'benchmark_cli', 'benchmark_pmwin', 'gis_cli',
            'report_cli', 'run_cli', 'diagnose_cli')
DIALOGS = (
    ('scenario_compare', 'ComparisonDialog'), ('calibration_dialog', 'CalibrationDialog'),
    ('zonebudget_dialog', 'ZoneBudgetDialog'), ('disv_dialog', 'DisvDialog'),
    ('modpath_dialog', 'ModpathDialog'), ('gis_dialog', 'GISDialog'),
    ('report_dialog', 'ReportDialog'), ('run_dialog', 'RunDialog'),
    ('diagnostics_dialog', 'DiagnosticsDialog'),
)
CORE = ('pump_viewer.io.modflow.disv', 'pump_viewer.io.modpath.reader',
        'pump_viewer.io.gis.formats', 'pump_viewer.io.reports.engine',
        'pump_viewer.io.runner.engine', 'pump_viewer.io.diagnostics.engine',
        'pump_viewer.io.mapped', 'pump_viewer.io.modflow.spatial',
        'pump_viewer.io.modflow.mf6_transport', 'pump_viewer.io.budget.zonebudget',
        'pump_viewer.io.observations.calibration', 'pump_viewer.ui.animation_export_dialog',
        'pump_viewer.ui.background', 'pump_viewer.ui.main_window',
        'matplotlib.backends.backend_pdf', 'matplotlib.backends.backend_qtagg',
        'flopy', 'PySide6.QtWidgets', 'pyvista', 'pyvistaqt', 'vtk')


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--output', type=Path, required=True)
    p.add_argument('--windows', action='store_true')
    p.add_argument('--require-frozen', action='store_true')
    p.add_argument('--require-gis', action='store_true')
    a = p.parse_args(argv)
    a.output.parent.mkdir(parents=True, exist_ok=True)
    report = dict(frozen=bool(getattr(sys, 'frozen', False)), steps={})
    def check(name, func):
        try:
            func(); report['steps'][name] = dict(status='PASS')
        except Exception as exc:
            report['steps'][name] = dict(status='FAIL', error=repr(exc))
        print(name, report['steps'][name], flush=True)
    def require_frozen():
        if not report['frozen']:
            raise RuntimeError('Not running inside frozen executable')
    if a.require_frozen:
        check('frozen', require_frozen)
    for name in CORE + tuple('pump_viewer.' + n for n in COMMANDS) + tuple('pump_viewer.ui.' + n for n, _ in DIALOGS):
        check(name, lambda n=name: importlib.import_module(n))
    for name in ('shapefile', 'pyproj', 'rasterio'):
        try:
            importlib.import_module(name)
        except ModuleNotFoundError as exc:
            report['steps'][name] = dict(status='SKIP' if not a.require_gis and exc.name == name else 'FAIL', error=str(exc))
        except Exception as exc:
            report['steps'][name] = dict(status='FAIL', error=repr(exc))
        else:
            report['steps'][name] = dict(status='PASS')
    if a.windows:
        from PySide6.QtWidgets import QApplication
        app = QApplication.instance() or QApplication(['PumpViewer'])
        app.setQuitOnLastWindowClosed(False)
        report['qt_platform'] = app.platformName()
        for module, cls in DIALOGS:
            def open_window(module=module, cls=cls):
                d = getattr(importlib.import_module('pump_viewer.ui.' + module), cls)()
                try:
                    d.show(); app.processEvents()
                    if not d.isVisible() or d.width() < 200 or d.height() < 200:
                        raise RuntimeError('Window not visible or invalid size')
                    if not d.grab().save(str(a.output.parent / (module + '.png'))):
                        raise RuntimeError('Screenshot failed')
                finally:
                    d.close(); d.deleteLater(); app.processEvents()
            check('window:' + cls, open_window)
        def load_window():
            from threading import Event
            from PySide6.QtCore import QTimer
            from pump_viewer.ui.background import LoadDialog
            shown = Event(); captured = []
            def operation():
                if not shown.wait(5): raise RuntimeError('Progress window did not appear')
                return 42
            d = LoadDialog(None, operation, lambda _: None)
            def capture():
                try:
                    captured.append(d.isVisible() and d.grab().save(str(a.output.parent / 'load_dialog.png')))
                finally:
                    shown.set()
            try:
                QTimer.singleShot(0, capture)
                if d.load() != 42 or captured != [True]:
                    raise RuntimeError('Progress dialog lifecycle failed')
            finally:
                shown.set(); d.deleteLater(); app.processEvents()
        check('window:LoadDialog', load_window)
    report['result'] = 'FAIL' if any(s['status'] == 'FAIL' for s in report['steps'].values()) else 'PASS'
    a.output.write_text(json.dumps(report, indent=2), encoding='utf-8')
    return int(report['result'] != 'PASS')
