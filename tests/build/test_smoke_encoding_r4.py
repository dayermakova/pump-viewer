"""Regression for GitHub Actions Windows cp1252 smoke-test stdout."""
from __future__ import annotations

import importlib.util
import io
from pathlib import Path


def _load_smoke():
    path = Path(__file__).resolve().parents[2] / 'build' / 'smoke_test.py'
    spec = importlib.util.spec_from_file_location('pv_smoke_encoding_r4', path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_cp1252_stream_reconfigured_before_cli_diagnostics(monkeypatch):
    smoke = _load_smoke()
    stream = io.TextIOWrapper(io.BytesIO(), encoding='cp1252')
    monkeypatch.setattr(smoke.sys, 'stdout', stream)
    smoke._configure_output_encoding()
    smoke._print_diagnostic('Стандартный MODFLOW')
    assert stream.encoding == 'utf-8'
    assert 'Стандартный MODFLOW'.encode('utf-8') in stream.buffer.getvalue()


def test_non_reconfigurable_ascii_stream_falls_back_without_exception(monkeypatch):
    smoke = _load_smoke()

    class PlainAscii:
        encoding = 'ascii'
        def __init__(self):
            self.output = ''
        def write(self, message):
            message.encode('ascii')
            self.output += message
        def flush(self):
            pass

    stream = PlainAscii()
    monkeypatch.setattr(smoke.sys, 'stdout', stream)
    smoke._configure_output_encoding()
    smoke._print_diagnostic('Ошибка: русский текст')
    assert r'\u041e' in stream.output


def test_cli_capture_retains_russian_help_even_when_print_is_escaped(monkeypatch):
    smoke = _load_smoke()
    fake = type('Result', (), {'stdout': 'Стандартный --modflow', 'stderr': '', 'returncode': 0})()
    monkeypatch.setattr(smoke.subprocess, 'run', lambda *a, **kw: fake)

    class PlainAscii:
        encoding = 'ascii'
        def write(self, value):
            value.encode('ascii')
        def flush(self):
            pass

    monkeypatch.setattr(smoke.sys, 'stdout', PlainAscii())
    result = smoke.run(Path('PumpViewer.exe'), ['--help'], expect_ok=True)
    assert 'Стандартный' in result.stdout
