"""LIC-02/SIGN-01/LIC-03 packaging checks; no macOS signing claimed here."""
import importlib.util
import json
import subprocess
import sys
from pathlib import Path
from unittest.mock import patch

import pytest

_BUILD_DIR = Path(__file__).resolve().parents[1] / "build"
# build.py also prepends its own directory at import time. Give all three
# imports a temporary *copy* of sys.path, then restore the original object.
# Otherwise build/build.py shadows the build namespace package for later tests.
with patch.object(sys, "path", [str(_BUILD_DIR), *sys.path]):
    import lic02
    import rc_tools
    _spec = importlib.util.spec_from_file_location("pv_build_for_lic02", _BUILD_DIR / "build.py")
    builder = importlib.util.module_from_spec(_spec)
    _spec.loader.exec_module(builder)


def test_packaging_import_preserves_sys_path():
    # Fresh interpreter: detect import-time pollution even if pytest has
    # previously imported the build namespace package in another test.
    script = """
import runpy
import sys
original = sys.path
before = original.copy()
runpy.run_path(sys.argv[1])
assert sys.path is original
assert sys.path == before, (before, sys.path)
"""
    result = subprocess.run([sys.executable, "-c", script, str(Path(__file__).resolve())],
                            cwd=_BUILD_DIR.parent, capture_output=True, text=True)
    assert result.returncode == 0, result.stdout + result.stderr


@pytest.mark.parametrize("name,expected", [
    ("Frameworks/libreadline.8.dylib", True),
    ("python3__dot__13/lib-dynload/readline.cpython-313-darwin.so", True),
    ("readline", True), ("libncurses.6.dylib", False),
    ("libvtkChartsCore.dylib", False), ("readline-notice.txt", False),
])
def test_readline_filter(name, expected):
    assert rc_tools.is_readline_path(name) is expected
    assert bool(rc_tools.filter_readline_toc([(name, "", "BINARY")])) is not expected


def test_readline_audit(tmp_path):
    (tmp_path / "libreadline.8.dylib").touch()
    assert rc_tools.audit_tree(tmp_path)[0]["reason"].startswith("LIC-03")


def test_native_link_check(tmp_path):
    (tmp_path / "binary").write_bytes(bytes.fromhex("cffaedfe"))
    with patch.object(rc_tools.subprocess, "run") as run:
        run.return_value.stdout = "binary:\n\t@rpath/libreadline.8.dylib (compatibility version 8.0.0)\n"
        assert rc_tools.readline_dependency_hits(tmp_path)[0]["dependency"] == "@rpath/libreadline.8.dylib"
        assert run.call_args.kwargs["check"] is True


def test_outer_sign_then_deep_verify(tmp_path):
    with patch.object(builder, "run") as run:
        builder.seal_macos_bundle(tmp_path)
        first, second = [x.args for x in run.call_args_list]
        assert first == ("codesign", "--force", "--sign", "-", "--timestamp=none", str(tmp_path))
        assert second == ("codesign", "--verify", "--deep", "--strict", "--verbose=2", str(tmp_path))


def test_verification_failure_propagates(tmp_path):
    with patch.object(builder, "run", side_effect=[None, RuntimeError("bad seal")]):
        with pytest.raises(RuntimeError, match="bad seal"):
            builder.seal_macos_bundle(tmp_path)


def test_main_order():
    # Inspect the actual integration, not a second implementation of the pipeline.
    source = Path(builder.__file__).read_text()
    start = source.index("def main()")
    positions = [source.index(x, start) for x in ("lic02.check_review(licensing_dir)",
        'run(sys.executable, "-m", "PyInstaller"', "lic02.stage_bundle(",
        "bad = rc_tools.audit_tree(app_root)", "internal.write_text(",
        "seal_macos_bundle(app_root)", 'run("hdiutil", "create"')]
    assert positions == sorted(positions)


def make_reviewed_fixture(root):
    root.mkdir()
    for name in lic02.DOCS:
        (root / name).write_text("test-only reviewed content")
    (root / "LICENSE").write_bytes(lic02.PRODUCT_LICENSE.read_bytes())
    for group, names in {"common": ["GPL-3", "LGPL-3", "MPL-2.0"],
                         "qt": ["notice"], "native": ["notice"],
                         "python": ["notice"], "fonts": ["notice"]}.items():
        for name in names:
            p = root / "LICENSES" / group / name
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text("test fixture only")
    (root / "THIRD_PARTY_INVENTORY.json").write_text(json.dumps({
        "review_status": "REVIEWED_PREBUILD", "final_component_mapping": [{
            "name": "test", "version": "1", "origin": "test fixture", "license_expression": "test",
            "shipped_paths_or_PYZ_modules": ["test"], "notice_files": ["LICENSES/qt/notice"],
            "review_evidence": "fixture"}]}))
    (root / "review.json").write_text(json.dumps({"status": "APPROVED_FOR_RC_BUILD", "reviewer": "test",
        "date": "test", "evidence": "test fixture", **dict.fromkeys(lic02.FLAGS, True)}))


def test_stage_and_tamper(tmp_path):
    root = tmp_path / "stage"
    make_reviewed_fixture(root)
    lic02.freeze(root)
    dest = tmp_path / "resources"
    dest.mkdir()
    record = lic02.stage_bundle(root, dest)
    assert record["status"] == "reviewed_prebuild_final_audit_required"
    assert (dest / "PumpViewerLicensing/LICENSE").is_file()
    (root / "THIRD_PARTY_LICENSES.md").write_text("different")
    with pytest.raises(ValueError, match="changed after review"):
        lic02.check_review(root)


def test_placeholder_rejected(tmp_path):
    root = tmp_path / "stage"
    make_reviewed_fixture(root)
    (root / "THIRD_PARTY_LICENSES.md").write_text("REVIEW_PENDING")
    with pytest.raises(ValueError, match="placeholder"):
        lic02.freeze(root)


def test_owner_pending_rejected(tmp_path):
    root = tmp_path / "stage"
    make_reviewed_fixture(root)
    p = root / "review.json"
    data = json.loads(p.read_text()); data["owner_licence_approved"] = False
    p.write_text(json.dumps(data))
    with pytest.raises(ValueError, match="incomplete"):
        lic02.freeze(root)


def test_missing_exact_notice(tmp_path):
    root = tmp_path / "stage"
    make_reviewed_fixture(root)
    (root / "LICENSES/qt/notice").unlink()
    with pytest.raises(ValueError, match="missing notice"):
        lic02.freeze(root)


def test_symlinks_rejected(tmp_path):
    root = tmp_path / "stage"
    make_reviewed_fixture(root)
    (root / "alias").symlink_to(root / "LICENSE")
    with pytest.raises(ValueError, match="symlink"):
        lic02.freeze(root)


def test_verify_bundle(tmp_path):
    root = tmp_path / "stage"
    make_reviewed_fixture(root)
    lic02.freeze(root)
    app = tmp_path / "PumpViewer.app"
    resources = app / "Contents/Resources"
    resources.mkdir(parents=True)
    record = lic02.stage_bundle(root, resources)
    (resources / "build-manifest.json").write_text(json.dumps({"lic02": record}))
    lic02.verify_bundle(app, root)
    (resources / "PumpViewerLicensing/LICENSE").write_text("tampered")
    with pytest.raises(ValueError, match="differ"):
        lic02.verify_bundle(app, root)


def test_owner_decisions_preserve_pending_technical_gate(tmp_path):
    root = tmp_path / "stage"
    root.mkdir()
    (root / "LICENSE").write_bytes(lic02.PRODUCT_LICENSE.read_bytes())
    review = {"status": "REVIEW_PENDING", "files_sha256": {},
              **dict.fromkeys(lic02.FLAGS, False)}
    (root / "review.json").write_text(json.dumps(review))
    evidence = root / "python-notice-collection.json"
    evidence.write_text("original evidence")
    lic02.record_owner_decisions(root)
    lic02.record_owner_decisions(root)  # idempotent
    result = json.loads((root / "review.json").read_text())
    assert result["owner_licence_approved"] is True
    assert result["owner_adhoc_distribution_approved"] is True
    assert result["owner_decisions"]["copyright_holder"] == "Daria Ermakova"
    assert result["status"] == "REVIEW_PENDING"
    assert all(result[k] is False for k in lic02.FLAGS[2:])
    assert result["files_sha256"] == {}
    assert evidence.read_text() == "original evidence"
    with pytest.raises(ValueError, match="incomplete"):
        lic02.check_review(root)


def test_owner_update_refuses_independently_edited_licence(tmp_path):
    (tmp_path / "LICENSE").write_text("independent terms")
    review = {"status": "REVIEW_PENDING", "files_sha256": {}}
    (tmp_path / "review.json").write_text(json.dumps(review))
    with pytest.raises(ValueError, match="independently edited"):
        lic02.record_owner_decisions(tmp_path)
    assert (tmp_path / "LICENSE").read_text() == "independent terms"
    assert json.loads((tmp_path / "review.json").read_text()) == review


def test_owner_update_refuses_frozen_stage(tmp_path):
    make_reviewed_fixture(tmp_path / "stage")
    lic02.freeze(tmp_path / "stage")
    with pytest.raises(ValueError, match="unfrozen"):
        lic02.record_owner_decisions(tmp_path / "stage")


@pytest.mark.parametrize("name,expected", [
    ("PySide6.QtPdf", True), ("PySide6/QtPdfWidgets.abi3.so", True),
    ("QtPdf.framework/Versions/A/QtPdf", True),
    ("PySide6/Qt/plugins/imageformats/libqpdf.dylib", True),
    ("Qt6Pdf.dll", True), ("QtWebEngineCore.framework/Versions/A/QtWebEngineCore", True),
    ("QtWebEngineProcess.app/Contents/MacOS/QtWebEngineProcess", True),
    ("PySide6/QtSvg.abi3.so", False), ("PIL.PdfImagePlugin", False),
    ("matplotlib.backends.backend_pdf", False), ("libvtkChartsCore.dylib", False),
])
def test_qt_pdf_filter(name, expected):
    assert rc_tools.is_qt_pdf_path(name) is expected
    assert bool(rc_tools.filter_qt_pdf_toc([(name, "", "BINARY")])) is not expected


def test_qt_pdf_source_alias_and_audit(tmp_path):
    assert not rc_tools.filter_qt_pdf_toc([("alias", "QtPdf.framework/QtPdf", "SYMLINK")])
    (tmp_path / "libqpdf.dylib").touch()
    assert rc_tools.audit_tree(tmp_path)[0]["reason"].startswith("LIC-04")


def test_pillow_copyleft_review_guard(tmp_path):
    (tmp_path / "libimagequant.4.dylib").touch()
    (tmp_path / "libfribidi.0.dylib").touch()
    assert len(rc_tools.audit_tree(tmp_path)) == 2
    assert not rc_tools.is_pillow_copyleft_path("LICENSES/python/pillow/LICENSE")
    (tmp_path / "binary").write_bytes(bytes.fromhex("cffaedfe"))
    with patch.object(rc_tools.subprocess, "run") as run:
        run.return_value.stdout = "binary:\n\t@rpath/QtPdf.framework/Versions/A/QtPdf (compatibility version 6.0.0)\n"
        assert rc_tools.additional_licence_dependency_hits(tmp_path)[0]["dependency"].endswith("/QtPdf")
        run.return_value.stdout = "binary:\n\t@rpath/libfribidi.0.dylib (compatibility version 0.0.0)\n"
        assert rc_tools.additional_licence_dependency_hits(tmp_path)[0]["dependency"].endswith("libfribidi.0.dylib")


def test_stage9k_draft_is_not_final_review(tmp_path):
    root = tmp_path / "stage"
    make_reviewed_fixture(root)
    p = root / "THIRD_PARTY_INVENTORY.json"
    inv = json.loads(p.read_text())
    inv["stage9k_pending"] = ["source evidence missing"]
    p.write_text(json.dumps(inv))
    with pytest.raises(ValueError, match="gaps still open"):
        lic02.freeze(root)
    inv["stage9k_pending"] = []
    inv["final_component_mapping"][0]["review_state"] = "UNREVIEWED_RC2_CANDIDATE"
    p.write_text(json.dumps(inv))
    with pytest.raises(ValueError, match="unreviewed draft"):
        lic02.freeze(root)


def test_prepare_requires_external_template(tmp_path, monkeypatch):
    monkeypatch.delenv(lic02.TEMPLATE_ENV, raising=False)
    with pytest.raises(ValueError, match=lic02.TEMPLATE_ENV):
        lic02.prepare(tmp_path / "stage")
    assert not (tmp_path / "stage").exists()


def test_prepare_rejects_old_product_licence(tmp_path, monkeypatch):
    template = tmp_path / "template"
    template.mkdir()
    (template / "LICENSE").write_text("old proprietary terms")
    monkeypatch.setenv(lic02.TEMPLATE_ENV, str(template))
    with pytest.raises(ValueError, match="current MIT"):
        lic02.prepare(tmp_path / "stage")
    assert not (tmp_path / "stage").exists()


def test_prepare_fresh_template_keeps_technical_gates_pending(tmp_path, monkeypatch):
    template = tmp_path / "template"
    template.mkdir()
    (template / "LICENSE").write_bytes(lic02.PRODUCT_LICENSE.read_bytes())
    (template / "LICENSES").mkdir()
    monkeypatch.setenv(lic02.TEMPLATE_ENV, str(template))
    monkeypatch.setattr(lic02.md, "distributions", lambda: [])
    stage = tmp_path / "stage"
    lic02.prepare(stage)
    assert (stage / "lgpl_replacement_test.sh").is_file()
    review = json.loads((stage / "review.json").read_text())
    assert review["status"] == "REVIEW_PENDING"
    assert all(review[k] is False for k in lic02.FLAGS[2:])
    with pytest.raises(ValueError, match="incomplete"):
        lic02.check_review(stage)


def test_old_product_licence_cannot_be_frozen(tmp_path):
    stage = tmp_path / "stage"
    make_reviewed_fixture(stage)
    (stage / "LICENSE").write_text("old proprietary terms")
    with pytest.raises(ValueError, match="current MIT"):
        lic02.freeze(stage)
