"""Shared helpers for Pump Viewer 1.0.0 builds and platform smoke tests."""
from __future__ import annotations

import hashlib
import os
import plistlib
import re
import struct
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

# Release floor for the pinned macOS RC2/RC3 dependency set. This is a
# packaging/launch requirement, not a claim that all 26.x builds were tested.
MACOS_MINIMUM = "26.0"
MACOS_BUNDLE_IDENTIFIER = "me.dayermakova.pumpviewer"


def macos_bundle_identifier(app_root: Path) -> str:
    """Fail closed unless the generated bundle is a regular foreground app."""
    with (Path(app_root) / "Contents" / "Info.plist").open("rb") as stream:
        info = plistlib.load(stream)
    for key in ("LSBackgroundOnly", "LSUIElement"):
        if info.get(key, False) is not False:
            raise ValueError(f"MAC-02: {key} must be absent or Boolean false")
    identifier = info.get("CFBundleIdentifier")
    if identifier != MACOS_BUNDLE_IDENTIFIER:
        raise ValueError(f"MAC-02: unexpected CFBundleIdentifier {identifier!r}")
    return identifier


def macos_bundle_minimum(app_root: Path) -> str:
    """Read and validate the actual bundle declaration before packaging."""
    with (Path(app_root) / "Contents" / "Info.plist").open("rb") as stream:
        value = plistlib.load(stream).get("LSMinimumSystemVersion")
    if value != MACOS_MINIMUM:
        raise ValueError(
            f"LSMinimumSystemVersion {value!r} != required {MACOS_MINIMUM!r}"
        )
    return value



def version() -> str:
    text = (ROOT / "src" / "pump_viewer" / "__init__.py").read_text(encoding="utf-8")
    return re.search(r'__version__\s*=\s*"([^"]+)"', text).group(1)


def release_channel() -> str:
    text = (ROOT / "src" / "pump_viewer" / "__init__.py").read_text(encoding="utf-8")
    match = re.search(r'__release_channel__\s*=\s*"([^"]+)"', text)
    return match.group(1) if match else "stable"


def display_version() -> str:
    return version() if release_channel() == "stable" else f"{version()} {release_channel()}"


def candidate() -> str:
    """Release label from PV_CANDIDATE (stable, beta, rc<N>, or dev)."""
    value = os.environ.get("PV_CANDIDATE", release_channel()).strip().lower() or release_channel()
    if not re.fullmatch(r"(stable|beta|rc\d+|dev)", value):
        raise SystemExit(f"Invalid candidate label {value!r}: use stable, beta, rc<N> or dev")
    return value


def platform_tag() -> str:
    if sys.platform == "darwin":
        import platform
        return "macos-arm64" if platform.machine().lower() in ("arm64", "aarch64") else "macos-x86_64"
    if sys.platform == "win32":
        return "windows-x64"
    return "linux-x86_64"


def artifact_name() -> str:
    ext = ".dmg" if sys.platform == "darwin" else ".zip"
    label = candidate()
    suffix = "" if label == "stable" else f"-{label}"
    return f"PumpViewer-{version()}{suffix}-{platform_tag()}{ext}"


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with Path(path).open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


PE_MACHINES = {0x8664: "x86_64", 0x14C: "x86", 0xAA64: "arm64"}


def binary_arch(path: Path) -> str:
    """Actual architecture(s) of an executable: Mach-O via lipo, PE via the COFF header."""
    path = Path(path)
    if sys.platform == "darwin":
        out = subprocess.run(["lipo", "-archs", str(path)], capture_output=True, text=True)
        return out.stdout.strip() or ("unknown: " + out.stderr.strip())
    data = path.read_bytes()[:4096]
    if data[:2] == b"MZ":
        pe = struct.unpack_from("<I", data, 0x3C)[0]
        machine = struct.unpack_from("<H", data, pe + 4)[0]
        return PE_MACHINES.get(machine, hex(machine))
    if data[:4] == b"\x7fELF":
        return {62: "x86_64", 183: "arm64"}.get(struct.unpack_from("<H", data, 18)[0], "elf-other")
    return "unknown"


# LIC-01: Qt GPL-only modules explicitly excluded from this release.
# Match Qt-specific names, not generic "Charts" (VTK vtkChartsCore is allowed).
# Also match QML VirtualKeyboard trees and unprefixed framework names.
QT_GPL_PATTERN = re.compile(
    r"(?:^|[/.])(?:lib)?qt(?:6)?(?:datavisualization|virtualkeyboard|charts|quickvirtualkeyboard)"
    r"|(?:^|/)virtualkeyboard(?:[/._-]|$)"
    r"|(?:^|/)(?:datavisualization|charts)\.framework(?:/|$)",
    re.I,
)


def is_forbidden_qt_path(path: str | Path) -> bool:
    return bool(QT_GPL_PATTERN.search(str(path).replace("\\", "/")))


def filter_qt_gpl_toc(toc):
    """Drop forbidden PyInstaller TOC destinations/sources, including symlinks.

    Apply after Analysis (hooks and native dependency collection) but before
    COLLECT/BUNDLE; never delete files from a completed .app.
    """
    kept = []
    for dest, source, kind in toc:
        if is_forbidden_qt_path(dest) or (source and is_forbidden_qt_path(source)):
            print(f"LIC-01 excluded {kind}: {dest}", flush=True)
        else:
            kept.append((dest, source, kind))
    return kept


# LIC-03: the unused GNU Readline extension/native library must not ship.
# Keep ncurses and unrelated names; verify all remaining native dependencies.
READLINE_PATTERN = re.compile(
    r"(?:^|/)(?:libreadline(?:[.\-][^/]*)?|readline(?:\.cpython-[^/]+|\.abi3)?\.so|readline)$",
    re.I,
)


def is_readline_path(path: str | Path) -> bool:
    return bool(READLINE_PATTERN.search(str(path).replace("\\", "/")))


def filter_readline_toc(toc):
    kept = []
    for dest, source, kind in toc:
        if is_readline_path(dest) or (source and is_readline_path(source)):
            print(f"LIC-03 excluded {kind}: {dest}", flush=True)
        else:
            kept.append((dest, source, kind))
    return kept


# LIC-04: unused Qt PDF and WebEngine, including imageformat plugin and aliases.
QT_PDF_PATTERN = re.compile(
    r"(?:^|[/.])(?:lib)?qt(?:6)?(?:pdf(?:widgets)?|webengine(?:core|widgets|quick|process)?)"
    r"(?=[/._-]|$)|(?:^|/)libqpdf(?:[.\-]|$)|(?:^|/)qpdf(?:[.\-]|$)", re.I)
# A matching native library is a stop-and-review finding, not an instruction
# to remove a dependency required by Pillow or another retained component.
PIL_COPYLEFT_PATTERN = re.compile(
    r"(?:^|/)(?:lib)?(?:imagequant|fribidi)(?=[.\-]|$)", re.I)


def is_qt_pdf_path(path: str | Path) -> bool:
    return bool(QT_PDF_PATTERN.search(str(path).replace("\\", "/")))


def is_pillow_copyleft_path(path: str | Path) -> bool:
    return bool(PIL_COPYLEFT_PATTERN.search(str(path).replace("\\", "/")))


def filter_qt_pdf_toc(toc):
    kept = []
    for dest, source, kind in toc:
        if is_qt_pdf_path(dest) or (source and is_qt_pdf_path(source)):
            print(f"LIC-04 excluded {kind}: {dest}", flush=True)
        else:
            kept.append((dest, source, kind))
    return kept


MACHO_MAGIC = {bytes.fromhex(x) for x in (
    "feedface", "cefaedfe", "feedfacf", "cffaedfe", "cafebabe", "bebafeca", "cafebabf", "bfbafeca")}


def _native_dependency_hits(app_root: Path, predicate) -> list[dict]:
    """Inspect arm64 native dependencies, not just filenames; fail on tool errors."""
    bad = []
    for p in sorted(Path(app_root).rglob("*")):
        if p.is_symlink() or not p.is_file():
            continue
        with p.open("rb") as f:
            if f.read(4) not in MACHO_MAGIC:
                continue
        result = subprocess.run(["otool", "-arch", "arm64", "-L", str(p)],
                                text=True, capture_output=True, check=True)
        for line in result.stdout.splitlines()[1:]:
            dep = line.strip().split(" (", 1)[0]
            if predicate(dep):
                bad.append({"path": str(p.relative_to(app_root)), "dependency": dep})
    return bad


def readline_dependency_hits(app_root: Path) -> list[dict]:
    return _native_dependency_hits(app_root, is_readline_path)


def additional_licence_dependency_hits(app_root: Path) -> list[dict]:
    return _native_dependency_hits(app_root, lambda dep: is_qt_pdf_path(dep)
                                   or is_pillow_copyleft_path(dep))


# Never shipped: client/model data, media, environments, VCS, caches, secrets.
FORBIDDEN = [
    (re.compile(r"(^|/)external-project(/|$)|private-model|\.blend$|\.rar$", re.I), "model/client data"),
    (re.compile(r"\.(mp4|mov|avi|mkv)$", re.I), "video media"),
    (re.compile(r"(^|/)\.venv(/|$)", re.I), "virtual environment"),
    (re.compile(r"(^|/)\.git(/|$)|(^|/)\.github(/|$)", re.I), "VCS metadata"),
    (re.compile(r"(^|/)(\.pytest_cache|\.mypy_cache|\.ruff_cache)(/|$)", re.I), "tool cache"),
    (re.compile(r"(^|/)(\.env|id_rsa|id_ed25519|credentials|hosts\.yml)$|\.(pem|p12|pfx|key)$", re.I), "secret"),
    (re.compile(r"(^|/)([^/]+\.npz|heads\.dat|budget\.dat|last_heads\.bin)$", re.I), "model results"),
    # FFmpeg is never shipped (RC1 decision): no executables and no libav*/libsw* libraries (e.g. from QtMultimedia)
    (re.compile(r"(^|/)(ffmpeg|ffprobe)(\.exe)?$|(^|/)(lib)?(avcodec|avformat|avutil|avdevice|avfilter|swscale|swresample)"
                r"[-.\w]*\.(so[.\d]*|dylib|dll)$", re.I), "FFmpeg (must not be bundled)"),
]


# Public files that merely look like a forbidden pattern (certifi's public CA bundle is not a secret).
ALLOWED = re.compile(r"(^|/)certifi/cacert\.pem$", re.I)


def audit_tree(root: Path) -> list[dict]:
    """Forbidden files inside a distribution tree (empty list = clean)."""
    root = Path(root)
    if not root.is_dir():
        raise ValueError(f"Distribution tree missing or not a directory: {root}")
    bad = []
    # Walk real directories once and inspect symlink entries themselves.
    # Propagate scan errors instead of treating an unreadable tree as clean.
    def on_error(exc):
        raise exc

    paths = (Path(directory) / name
             for directory, dirs, files in os.walk(root, followlinks=False, onerror=on_error)
             for name in sorted(dirs + files))
    for p in paths:
        rel = p.relative_to(root).as_posix()
        if is_forbidden_qt_path(rel) or (
            p.is_symlink() and is_forbidden_qt_path(os.readlink(p))
        ):
            bad.append(dict(path=rel, reason="LIC-01: forbidden Qt GPL component"))
            continue
        if is_readline_path(rel) or (p.is_symlink() and is_readline_path(os.readlink(p))):
            bad.append(dict(path=rel, reason="LIC-03: GNU Readline excluded"))
            continue
        if is_qt_pdf_path(rel) or (p.is_symlink() and is_qt_pdf_path(os.readlink(p))):
            bad.append(dict(path=rel, reason="LIC-04: unused Qt PDF/WebEngine excluded"))
            continue
        # Licence documentation is not itself a bundled native library.
        if is_pillow_copyleft_path(rel) or (p.is_symlink() and is_pillow_copyleft_path(os.readlink(p))):
            bad.append(dict(path=rel, reason="LIC-05: unexpected imagequant/FriBiDi library; review required"))
            continue
        if ALLOWED.search(rel):
            continue
        for rx, why in FORBIDDEN:
            if rx.search(rel):
                bad.append(dict(path=rel, reason=why))
                break
    return bad


if __name__ == "__main__":
    import argparse
    import json

    parser = argparse.ArgumentParser(description="Fail-closed distribution content audit")
    parser.add_argument("root", type=Path, help="Extracted distribution or .app directory")
    args = parser.parse_args()
    try:
        hits = audit_tree(args.root)
    except (OSError, ValueError) as exc:
        parser.exit(2, f"Content audit error: {exc}\n")
    print(json.dumps({"root": str(args.root), "pass": not hits, "hits": hits}, indent=2))
    raise SystemExit(1 if hits else 0)
