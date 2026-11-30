"""Package-safe frozen entry point for native Pump Viewer builds.

Windows console/code-page defaults can be cp1252 in CI stdout pipes even
with modern Python. Emit UTF-8 for the Cyrillic argparse --help and errors.
This is intentionally limited to frozen startup; the source CLI remains
unchanged, and macOS/Linux terminal encodings are not modified.
"""
from __future__ import annotations

import sys


def _configure_frozen_stdio() -> None:
    if sys.platform != "win32":
        return
    for stream in (sys.stdout, sys.stderr):
        # sys.stdout can be None or a custom stream in GUI launches/tests.
        if stream is not None and callable(getattr(stream, "reconfigure", None)):
            stream.reconfigure(encoding="utf-8", errors="replace")


if __name__ == "__main__":
    _configure_frozen_stdio()
    from pump_viewer.cli import main
    raise SystemExit(main())
