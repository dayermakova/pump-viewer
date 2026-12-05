"""Choose Qt platform before any test can create the session QApplication."""
import os
import sys

os.environ.setdefault("QT_QPA_PLATFORM", "cocoa" if sys.platform == "darwin" else "offscreen")
