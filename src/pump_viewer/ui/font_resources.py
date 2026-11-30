"""Locate the bundled DejaVu Sans font in source and frozen distributions."""
from __future__ import annotations

import sys
from pathlib import Path


def _font_candidates(
    *,
    module_file: str | Path,
    frozen_root: str | Path | None,
    executable: str | Path,
) -> tuple[Path, ...]:
    candidates: list[Path] = []
    relative = Path("pump_viewer_assets") / "fonts" / "DejaVuSans.ttf"

    # PyInstaller one-folder/one-file extraction root.
    if frozen_root:
        candidates.append(Path(frozen_root) / relative)

    exe = Path(executable).resolve()
    # macOS .app: Contents/Resources; Windows/Linux onedir: executable folder.
    if exe.parent.name == "MacOS" and exe.parent.parent.name == "Contents":
        candidates.append(exe.parent.parent / "Resources" / relative)
    candidates.append(exe.parent / relative)

    # Repository source tree: src/pump_viewer/ui/font_resources.py -> repo root.
    module = Path(module_file).resolve()
    try:
        repository_root = module.parents[3]
        candidates.append(repository_root / "assets" / "fonts" / "DejaVuSans.ttf")
    except IndexError:
        pass

    # Allow a font staged beside the package module in downstream distributions.
    candidates.append(module.parent / "fonts" / "DejaVuSans.ttf")

    # Preserve compatibility with PyInstaller's macOS resource placement.
    if frozen_root:
        root = Path(frozen_root)
        candidates.append(root.parent / "Resources" / relative)

    # Stable de-duplication without requiring paths to exist.
    return tuple(dict.fromkeys(candidates))


def bundled_cyrillic_font() -> str | None:
    """Return the first existing bundled DejaVu Sans font path, otherwise None."""
    candidates = _font_candidates(
        module_file=__file__,
        frozen_root=getattr(sys, "_MEIPASS", None),
        executable=sys.executable,
    )
    for candidate in candidates:
        if candidate.is_file():
            return str(candidate)
    return None
