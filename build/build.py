"""Native Pump Viewer build (PyInstaller onedir; macOS .app in a DMG, Windows onedir ZIP).

Stage 9.6B: one version (src/pump_viewer/__init__.py), candidate label from PV_CANDIDATE (rc1, rc2, ...;
'dev' for local tries), a machine-readable build manifest INSIDE the distribution and next to it,
a content audit (no model/client data, media, .venv, caches or secrets) and a disk-space check before
packaging. `python build/build.py --finalize` (after the Windows ZIP step) hashes the final artifact
and writes SHA256SUMS-<platform>.txt. FFmpeg is never bundled.
"""
from __future__ import annotations

import json
import os
import platform
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import rc_tools  # noqa: E402
import lic02  # noqa: E402

ROOT = rc_tools.ROOT
DIST = ROOT / "dist"
SPEC = ROOT / "build" / "pump_viewer.spec"
MIN_FREE = 3 * 2 ** 30


def run(*args: str) -> None:
    print("+", " ".join(args), flush=True)
    subprocess.run(args, cwd=ROOT, check=True)


def _versions() -> dict:
    from importlib.metadata import version, PackageNotFoundError
    out = {}
    for name in ("PyInstaller", "numpy", "flopy", "PySide6", "shiboken6", "pyvista", "pyvistaqt", "vtk",
                 "pillow", "matplotlib", "scipy"):
        try:
            out[name] = version(name)
        except PackageNotFoundError:
            out[name] = "not-installed"
    try:
        from PySide6.QtCore import qVersion
        out["Qt"] = qVersion()
    except Exception as exc:
        out["Qt"] = f"unavailable ({type(exc).__name__})"
    try:
        import vtk
        out["VTK (runtime)"] = vtk.vtkVersion.GetVTKVersion()
    except Exception as exc:
        out["VTK (runtime)"] = f"unavailable ({type(exc).__name__})"
    return out


def _commit() -> str:
    """The commit actually checked out (not merely the dispatch ref)."""
    try:
        return subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()
    except Exception:
        return os.environ.get("PV_COMMIT_SHA") or os.environ.get("GITHUB_SHA") or "unknown"


def _executable(app_root: Path) -> Path:
    if sys.platform == "darwin":
        return app_root / "Contents" / "MacOS" / "PumpViewer"
    return app_root / ("PumpViewer.exe" if sys.platform == "win32" else "PumpViewer")


def base_manifest(app_root: Path) -> dict:
    exe = _executable(app_root)
    files = [p for p in app_root.rglob("*") if p.is_file()]
    run_id = os.environ.get("GITHUB_RUN_ID")
    return {
        "product": "Pump Viewer",
        "version": rc_tools.version(),
        "release_channel": rc_tools.release_channel(),
        "display_version": rc_tools.display_version(),
        "candidate": rc_tools.candidate().upper(),
        "commit_sha": _commit(),
        "platform": platform.platform(),
        "system": platform.system(),
        "architecture": platform.machine(),
        "executable_architecture": rc_tools.binary_arch(exe) if exe.is_file() else "missing",
        "python": sys.version.split()[0],
        "packages": _versions(),
        "FFmpeg bundled": False,
        "ffmpeg": {
            "bundled": False,
            "discovery": "user path (--ffmpeg-path / GUI export dialog) -> bundle (none shipped) -> PATH",
            "without_ffmpeg": "MP4 disabled with a diagnostic; GIF and PNG sequence work",
        },
        "build_workflow": {
            "run_id": run_id or "local",
            "run_url": (f"{os.environ.get('GITHUB_SERVER_URL', 'https://github.com')}/"
                        f"{os.environ.get('GITHUB_REPOSITORY', '')}/actions/runs/{run_id}") if run_id else None,
            "workflow": os.environ.get("GITHUB_WORKFLOW", "local"),
            "runner": os.environ.get("RUNNER_NAME"),
            "image": os.environ.get("ImageOS"),
        },
        "built_at_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "bundle_identifier": rc_tools.macos_bundle_identifier(app_root) if sys.platform == "darwin" else None,
        "minimum_macos": rc_tools.macos_bundle_minimum(app_root) if sys.platform == "darwin" else None,
        "files_in_distribution": len(files),
        "size_bytes_uncompressed": sum(p.stat().st_size for p in files),
        "content_audit": "clean (no model/client data, media, .venv, caches, secrets, FFmpeg or LIC-01 Qt components)",
        "lic01": {"status": "PASS", "forbidden_path_hits": 0,
                  "scope": "named Qt modules and plugins; not a full licence audit"},
        "signing": "ad-hoc (no Developer ID)" if sys.platform == "darwin" else "not signed",
        "notarization": "not notarized",
        "public_release": "none (candidate artifact only; no tag, no GitHub Release)",
    }


def seal_macos_bundle(app_root: Path) -> None:
    """Nested code was signed by PyInstaller; resources have now been finalized."""
    run("codesign", "--force", "--sign", "-", "--timestamp=none", str(app_root))
    run("codesign", "--verify", "--deep", "--strict", "--verbose=2", str(app_root))


def main() -> int:
    if "--finalize" in sys.argv:
        return finalize()
    if sys.version_info[:2] != (3, 13):
        raise SystemExit(f"Expected Python 3.13, got {sys.version.split()[0]}")
    for need in ("src/pump_viewer/cli.py", "build/frozen_entry.py", "pyproject.toml"):
        if not (ROOT / need).is_file():
            raise SystemExit(f"Missing {need}")
    if sys.platform == "darwin" and rc_tools.release_channel() == "stable":
        raise SystemExit("Stable macOS distribution requires scripts/release_100.py (candidate-specific LIC-02 audit and frozen review).")
    licensing_dir = None
    if sys.platform == "darwin":
        value = os.environ.get("PV_LIC02_DIR")
        if not value:
            raise SystemExit("LIC-02: set PV_LIC02_DIR to the reviewed licensing staging directory")
        licensing_dir = Path(value).expanduser().resolve()
        lic02.check_review(licensing_dir)
    DIST.mkdir(parents=True, exist_ok=True)
    for old in (DIST / "PumpViewer", DIST / "PumpViewer.app"):
        if old.is_dir():
            shutil.rmtree(old)
        elif old.exists():
            old.unlink()
    for old in DIST.glob("PumpViewer-*.dmg"):
        old.unlink()
    for old in (DIST / "build-manifest.json",):
        old.unlink(missing_ok=True)

    free = shutil.disk_usage(DIST).free
    print(f"Free disk before PyInstaller: {free / 2 ** 30:.1f} GiB", flush=True)
    if free < MIN_FREE:
        raise SystemExit(f"Not enough disk space for the build: {free} bytes free, need {MIN_FREE}")

    run(sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean", str(SPEC))

    if sys.platform == "darwin":
        app_root = DIST / "PumpViewer.app"
        internal = app_root / "Contents" / "Resources" / "build-manifest.json"
    else:
        app_root = DIST / "PumpViewer"
        internal = app_root / "build-manifest.json"
    exe = _executable(app_root)
    if not exe.is_file():
        raise SystemExit(f"PyInstaller output missing: {exe}")

    lic_record = None
    if sys.platform == "darwin":
        dependencies = rc_tools.readline_dependency_hits(app_root)
        if dependencies:
            print(json.dumps(dependencies, indent=2), flush=True)
            raise SystemExit("LIC-03: retained Mach-O depends on GNU Readline")
        dependencies = rc_tools.additional_licence_dependency_hits(app_root)
        if dependencies:
            print(json.dumps(dependencies, indent=2), flush=True)
            raise SystemExit("LIC-04/05: retained Mach-O depends on an excluded/review-required library")
        lic_record = lic02.stage_bundle(licensing_dir, internal.parent)

    bad = rc_tools.audit_tree(app_root)
    if bad:
        print(json.dumps(bad, indent=1), flush=True)
        raise SystemExit(f"Content audit failed: {len(bad)} forbidden file(s) in the distribution")

    manifest = base_manifest(app_root)
    if lic_record is not None:
        manifest["lic02"] = lic_record
        manifest["lic03"] = {"status": "PASS", "readline_path_hits": 0, "native_dependency_hits": 0}
        manifest["lic04"] = {"status": "PASS", "qt_pdf_webengine_path_hits": 0, "native_dependency_hits": 0}
        manifest["lic05"] = {"status": "native path/link scan PASS; embedded Pillow feature review separate"}
    internal.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Internal build manifest: {internal}", flush=True)

    free = shutil.disk_usage(DIST).free
    need = manifest["size_bytes_uncompressed"] + 2 ** 28
    print(f"Free disk before packaging: {free / 2 ** 30:.1f} GiB (need ~{need / 2 ** 30:.2f})", flush=True)
    if free < need:
        raise SystemExit("Not enough disk space to package the distribution")

    if sys.platform == "darwin":
        # No mutations inside app_root after this point. The artifact checksum
        # and verification outcome belong only in the external manifest.
        seal_macos_bundle(app_root)
        manifest["signature_verification"] = "codesign --verify --deep --strict: PASS"
        dmg = DIST / rc_tools.artifact_name()
        run("hdiutil", "create", "-volname", f"Pump Viewer {manifest['version']} {manifest['candidate']}",
            "-srcfolder", str(app_root), "-ov", "-format", "UDZO", str(dmg))
        run("hdiutil", "verify", str(dmg))
    (DIST / "build-manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    if sys.platform == "darwin":
        return finalize()
    return 0


def finalize() -> int:
    """External manifest + SHA256SUMS for the final artifact (DMG or ZIP)."""
    name = rc_tools.artifact_name()
    artifact = DIST / name
    if not artifact.is_file():
        raise SystemExit(f"Artifact missing: {artifact}")
    path = DIST / "build-manifest.json"
    manifest = json.loads(path.read_text(encoding="utf-8"))
    digest = rc_tools.sha256(artifact)
    manifest["artifact"] = {"name": name, "size_bytes": artifact.stat().st_size, "sha256": digest}
    out = DIST / f"build-manifest-{rc_tools.platform_tag()}.json"
    out.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    (DIST / f"SHA256SUMS-{rc_tools.platform_tag()}.txt").write_text(f"{digest}  {name}\n", encoding="utf-8")
    print(f"{digest}  {name}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
