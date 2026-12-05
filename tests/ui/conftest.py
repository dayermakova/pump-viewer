"""Use native Cocoa on Mac, offscreen Qt on Linux; PyVista renders offscreen."""
import os
import sys
os.environ.setdefault('QT_QPA_PLATFORM','cocoa' if sys.platform == 'darwin' else 'offscreen')
import pytest
pytest.importorskip('pytestqt')
pytest.importorskip('PySide6')
pv=pytest.importorskip('pyvista')
pytest.importorskip('pyvistaqt')
pv.OFF_SCREEN=True
