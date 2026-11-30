"""Run with QT_QPA_PLATFORM=offscreen; PyVista renders offscreen."""
import os
os.environ.setdefault('QT_QPA_PLATFORM','offscreen')
import pytest
pytest.importorskip('pytestqt')
pytest.importorskip('PySide6')
pv=pytest.importorskip('pyvista')
pytest.importorskip('pyvistaqt')
pv.OFF_SCREEN=True
