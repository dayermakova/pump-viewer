#!/usr/bin/env python3
"""Fail-closed checks for the public Pump Viewer 1.0.0 source tree."""
from __future__ import annotations
import fnmatch, json, os, re, subprocess, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
errors = []

def fail(msg): errors.append(msg)

def text(path):
    try: return (ROOT / path).read_text(encoding="utf-8")
    except Exception as exc:
        fail(f"Cannot read {path}: {exc}")
        return ""

init = text("src/pump_viewer/__init__.py")
pyproject = text("pyproject.toml")
cli = text("src/pump_viewer/cli.py")
ui = text("src/pump_viewer/ui/main_window.py")
spec = text("build/pump_viewer.spec")
manifest = text("build/manifest.template.json")

checks = [
    (text("VERSION").strip() == "1.0.0", "VERSION must be 1.0.0"),
    ('__version__ = "1.0.0"' in init, "package __version__ must be 1.0.0"),
    ('__release_channel__ = "stable"' in init, "release channel must be stable"),
    ('version = "1.0.0"' in pyproject, "pyproject version must be 1.0.0"),
    ("__display_version__" in cli and "0.10.0" not in cli and "1.0.0" not in cli, "CLI must use the central display version"),
    ("__display_version__" in ui, "GUI title/About must use the central display version"),
    ('"CFBundleShortVersionString": product_version()' in spec, "Info.plist short version must use the central version"),
    ('"CFBundleVersion": product_version()' in spec, "Info.plist build version must use the central version"),
    ('"release_channel": "stable"' in manifest, "build manifest template must state stable channel"),
    ('"PumpViewerReleaseChannel": product_channel()' in spec, "Info.plist channel must use the central release channel"),
]
for ok, msg in checks:
    if not ok: fail(msg)

required = ["LICENSE","README.md","README.ru.md","THIRD_PARTY_NOTICES",
            "RELEASE_NOTES_v1.0.0.md","CHANGELOG.md","MF6_MVP_01.md","KNOWN_LIMITATIONS.md","docs/index.html",
            "build/lic02.py","build/lgpl_replacement_test.sh"]
for p in required:
    if not (ROOT/p).is_file(): fail(f"required public file missing: {p}")

excluded_globs = [
    "README_H*.md","README_I.md","README_J.md","README_V1_STAGE*.md",
    "RC1_PROVENANCE.md","V1_RELEASE_CHECKLIST.md","DELETE.txt","LINUX.md",
    "docs/briefs/*","docs/internal/*","docs/control_cells.md","docs/pmwin_discret.md",
    "docs/MODULES.md","docs/V1_stage9_checksums_*.txt",
    "build/README*.md","build/stage9*","build/rc_smoke.py",
    "build/linux_smoke.sh","build/package_windows.py",
    "release_licensing/*","incoming/*","evidence/*","docs/chats/*",
    "tests/test_stage9l_reconcile.py","tests/test_stage9m_review.py","tests/test_stage9n_qtcore_resume.py",".github/workflows/build.yml","THIRD_PARTY_LICENSES.md"
]
try:
    tracked = subprocess.check_output(["git", "ls-files", "-z"], cwd=ROOT).decode("utf-8").split("\0")
    tracked = [p for p in tracked if p]
    if subprocess.run(["git", "diff", "--quiet", "--"], cwd=ROOT).returncode != 0:
        fail("tracked worktree differs from index; stage intended changes first")
except Exception as exc:
    fail(f"git ls-files failed (run from a Git checkout): {exc}")
    tracked = []
for p in required:
    if p not in tracked:
        fail(f"required public file is not indexed: {p}")
for p in tracked:
    if any(fnmatch.fnmatch(p, pat) for pat in excluded_globs):
        fail(f"internal file remains tracked: {p}")
    if p.startswith("docs/") and not (
        p in {"docs/index.html", "docs/_config.yml", "docs/.nojekyll", "docs/style.css",
              "docs/assets/contours.png", "docs/assets/report-page.png", "docs/assets/screenshot-main.png",
              "docs/assets/demo/pump-viewer-1.0.0-demo.mp4",
              "docs/assets/demo/pump-viewer-1.0.0-demo-poster.jpg"}
        or p.startswith("docs/assets/screenshots/")
        or p.startswith("docs/assets/video/")
    ):
        fail(f"unexpected docs file tracked: {p}")

# Scan indexed UTF-8 text for private workstation paths, including bare roots.
# Construct the expression so the detector does not match its own source.
private_path = re.compile(r"/" + r"(?:workspace|Users|home)(?=/|[\s\x22\x27]|$)")
denylist = os.environ.get('PV_PRIVATE_DENYLIST')
private_tokens = []
if denylist:
    deny_path = Path(denylist).resolve()
    if deny_path.is_relative_to(ROOT):
        fail('Private denylist must be outside the repository')
    else:
        private_tokens = [line.strip().casefold() for line in deny_path.read_text().splitlines() if line.strip()]
for p in tracked:
    if any(token in p.casefold() for token in private_tokens):
        fail('Private identifier in indexed filename (see local index)')
    if Path(p).suffix.lower() in {".vtu", ".pvtu", ".pvd", ".vtkhdf"} or Path(p).name.lower() in {"heads.dat", "last_heads.bin", "budget.dat", "export-summary.json", "acceptance.local.json"} or Path(p).name.endswith(".local.json") or any(".partial-" in part for part in Path(p).parts):
        fail(f"local scientific artifact indexed: {p}")
    fp = ROOT/p
    if not fp.is_file():
        fail(f"tracked file missing from worktree: {p}")
        continue
    try:
        data = subprocess.check_output(["git", "show", ":" + p], cwd=ROOT).decode("utf-8")
    except UnicodeDecodeError: continue
    except subprocess.CalledProcessError:
        fail(f"cannot read indexed file: {p}")
        continue
    if any(token in data.casefold() for token in private_tokens):
        fail(f"Private identifier in indexed text: {p}")
    if Path(p).name == "metadata.json" and "source_grid_shape" in data and "timesteps" in data:
        fail(f"scientific export metadata indexed: {p}")
    if private_path.search(data):
        fail(f"private local path remains in tracked file: {p}")

if errors:
    print("FAIL — public release verification")
    for e in errors: print(" -",e)
    raise SystemExit(1)
print("PASS — version metadata, public files, excluded internal paths and local-path scan")
