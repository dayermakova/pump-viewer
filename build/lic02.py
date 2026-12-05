"""Stage and validate reviewed distribution notices; no network access or legal inference."""
from __future__ import annotations

import argparse
import hashlib
import importlib.metadata as md
import json
import os
import re
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PRODUCT_LICENSE = ROOT / "LICENSE"
TEMPLATE_ENV = "PV_LIC02_TEMPLATE_DIR"
DOCS = ("LICENSE", "THIRD_PARTY_LICENSES.md", "LGPL_SOURCE_ACCESS.md",
        "LGPL_REPLACEMENT_GUIDE.md", "THIRD_PARTY_INVENTORY.json", "LIC02_VERIFICATION.md",
        "lgpl_replacement_test.sh")
FLAGS = ("owner_licence_approved", "owner_adhoc_distribution_approved", "notice_mapping_reviewed",
         "native_and_embedded_components_reviewed", "source_correspondence_and_access_verified",
         "lgpl_rights_preserved", "modified_library_test_ready")



# Decisions supplied by the owner in the Stage 9.6J hand-off. This is not
# an attestation of third-party compliance or permission to publish.
OWNER_DECISIONS = {
    "copyright_holder": "Daria Ermakova",
    "github_account": "dayermakova",
    "product_policy": "MIT application source; third-party terms preserved",
    "signature_policy": "ad-hoc; no Developer ID; no notarization",
    "distribution_channel": "GitHub",
    "requested_source_policy": "corresponding source access requires verification",
    "network_source_policy_status": "DIRECT_DOWNLOAD_REQUIRED_NOT_VERIFIED",
    "evidence": "Owner release decisions for 0.9.0 beta; no technical attestation",
}


def record_owner_decisions(root: Path) -> None:
    """Update an unfrozen stage without replacing collected upstream evidence."""
    review_path = root / "review.json"
    licence_path = root / "LICENSE"
    for p in (root, review_path, licence_path):
        if p.is_symlink():
            raise ValueError(f"LIC-02 refuses symlink: {p}")
    review = json.loads(review_path.read_text(encoding="utf-8"))
    if review.get("status") != "REVIEW_PENDING" or review.get("files_sha256"):
        raise ValueError("LIC-02 owner update requires an unfrozen pending stage")
    approved_text = PRODUCT_LICENSE.read_bytes()
    if licence_path.read_bytes() != approved_text:
        raise ValueError("LIC-02 refuses to overwrite an independently edited product licence")
    # Do not touch the existing technical attestations, reviewer or evidence.
    # In particular, a written offer is not verified network source access.
    review["owner_licence_approved"] = True
    review["owner_adhoc_distribution_approved"] = True
    review["owner_decisions"] = dict(OWNER_DECISIONS)
    licence_path.write_bytes(approved_text)
    review_path.write_text(json.dumps(review, indent=2)+"\n", encoding="utf-8")


def digest(p: Path) -> str:
    with p.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def payload_files(root: Path) -> dict[str, str]:
    out = {}
    for p in sorted(root.rglob("*")):
        if p.is_symlink():
            raise ValueError(f"LIC-02: symlink in notice staging: {p}")
        if p.is_file():
            rel = p.relative_to(root).as_posix()
            if rel == "review.json":
                continue
            if rel not in (*DOCS, "python-notice-collection.json") and not rel.startswith("LICENSES/"):
                raise ValueError(f"LIC-02 unexpected staged file: {rel}")
            if not p.stat().st_size:
                raise ValueError(f"LIC-02 empty staged file: {rel}")
            out[rel] = digest(p)
    return out


def prepare(out: Path) -> None:
    if out.exists():
        raise ValueError(f"Use a new staging directory: {out}")
    value = os.environ.get(TEMPLATE_ENV)
    if not value:
        raise ValueError(f"LIC-02: set {TEMPLATE_ENV} to a fresh beta licensing template outside the public tree")
    template = Path(value).expanduser().resolve()
    if not template.is_dir():
        raise ValueError(f"LIC-02 template missing: {template}")
    if template == ROOT or ROOT in template.parents:
        raise ValueError("LIC-02 template must be outside the public tree")
    if (template / "review.json").exists():
        raise ValueError("LIC-02 template must not contain an existing review")
    if (template / "LICENSE").read_bytes() != PRODUCT_LICENSE.read_bytes():
        raise ValueError("LIC-02 template must contain the current MIT product licence")
    if any(p.is_symlink() for p in template.rglob("*")):
        raise ValueError("LIC-02 template must not contain symlinks")
    shutil.copytree(template, out)
    shutil.copy2(ROOT / "build/lgpl_replacement_test.sh", out / "lgpl_replacement_test.sh")
    records = []
    for d in sorted(md.distributions(), key=lambda x: (x.metadata.get("Name", "").lower(), x.version)):
        name = d.metadata.get("Name", "unknown")
        safe = re.sub(r"[^A-Za-z0-9_.-]", "_", name + "-" + d.version)
        copies = []
        declared = {x.replace("\\", "/") for x in (d.metadata.get_all("License-File") or [])}
        missing = set(declared)
        for f in d.files or ():
            parts = f.parts
            if not parts or ".." in parts or f.is_absolute():
                continue
            # Collect only license/notice metadata and explicit License-File entries,
            # preserving the upstream text, not the metadata's abbreviated licence field.
            idx = next((i for i, x in enumerate(parts) if x.endswith(".dist-info")), None)
            if idx is None or idx + 1 == len(parts):
                continue
            rel = Path(*parts[idx + 1:])
            rels = rel.as_posix()
            logical = rels.removeprefix("licenses/")
            if not (rel.parts[0].lower() == "licenses" or rels in declared or logical in declared
                    or re.match(r"(?i)^(license|licence|copying|copyright|notice|authors)([._-]|$)", rel.name)):
                continue
            source = Path(d.locate_file(f))
            if not source.is_file():
                continue
            dest = out / "LICENSES/python" / safe / rel
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, dest)
            copies.append(dest.relative_to(out).as_posix())
            missing.discard(rels)
            missing.discard(logical)
        records.append(dict(name=name, version=d.version, licence_files=copies,
                            missing_declared_files=sorted(missing)))
    # Record installed environment, not evidence of distribution membership.
    (out / "python-notice-collection.json").write_text(json.dumps(records, indent=2)+"\n", encoding="utf-8")
    for name in ("qt", "native", "fonts"):
        (out / "LICENSES" / name).mkdir(exist_ok=True)
    review = {"status": "REVIEW_PENDING", "reviewer": "", "date": "", "evidence": "",
              **dict.fromkeys(FLAGS, False), "files_sha256": {}}
    (out / "review.json").write_text(json.dumps(review, indent=2)+"\n", encoding="utf-8")
    record_owner_decisions(out)


def check_review(root: Path, *, check_hashes: bool = True) -> dict:
    if not root.is_dir():
        raise ValueError(f"LIC-02 staging missing: {root}")
    review = json.loads((root / "review.json").read_text(encoding="utf-8"))
    if review.get("status") != "APPROVED_FOR_RC_BUILD" or any(review.get(k) is not True for k in FLAGS):
        raise ValueError("LIC-02 review/owner decisions incomplete; RC build blocked")
    for key in ("reviewer", "date", "evidence"):
        if not isinstance(review.get(key), str) or not review[key].strip():
            raise ValueError(f"LIC-02 review missing {key}")
    files = payload_files(root)
    if (root / "LICENSE").read_bytes() != PRODUCT_LICENSE.read_bytes():
        raise ValueError("LIC-02 staged product licence differs from current MIT licence")
    for name in DOCS:
        p = root / name
        if name not in files or not p.stat().st_size:
            raise ValueError(f"LIC-02 missing {name}")
        if "REVIEW_PENDING" in p.read_text(encoding="utf-8"):
            raise ValueError(f"LIC-02 unresolved placeholder in {name}")
    inv = json.loads((root / "THIRD_PARTY_INVENTORY.json").read_text(encoding="utf-8"))
    if inv.get("review_status") != "REVIEWED_PREBUILD" or not inv.get("final_component_mapping"):
        raise ValueError("LIC-02 component mapping not reviewed")
    if inv.get("stage9k_pending"):
        raise ValueError("LIC-02 Stage 9.6K evidence gaps still open")
    for row in inv["final_component_mapping"]:
        if row.get("review_state") == "UNREVIEWED_RC2_CANDIDATE":
            raise ValueError(f"LIC-02 unreviewed draft inventory row: {row.get('name')}")
        for key in ("name", "version", "origin", "license_expression", "shipped_paths_or_PYZ_modules", "notice_files", "review_evidence"):
            if not row.get(key):
                raise ValueError(f"LIC-02 incomplete inventory row: {row.get('name')} / {key}")
        if not isinstance(row["notice_files"], list) or any(not isinstance(n, str) or not n.startswith("LICENSES/") or n not in files for n in row["notice_files"]):
            raise ValueError(f"LIC-02 missing notice file: {row['name']}")
    for name in ("GPL-3", "LGPL-3", "MPL-2.0"):
        if "LICENSES/common/" + name not in files:
            raise ValueError(f"LIC-02 missing common licence text: {name}")
    for group in ("qt", "native", "fonts", "python"):
        if not any(k.startswith(f"LICENSES/{group}/") for k in files):
            raise ValueError(f"LIC-02 missing exact notices: {group}")
    if check_hashes and review.get("files_sha256") != files:
        raise ValueError("LIC-02 staging content changed after review; re-review and freeze")
    return review


def freeze(root: Path) -> None:
    review = check_review(root, check_hashes=False)
    review["files_sha256"] = payload_files(root)
    (root / "review.json").write_text(json.dumps(review, indent=2)+"\n", encoding="utf-8")
    check_review(root)


def stage_bundle(root: Path, resources: Path) -> dict:
    review = check_review(root)
    target = resources / "PumpViewerLicensing"
    if target.exists() or target.is_symlink():
        raise ValueError(f"LIC-02 refuses overwrite: {target}")
    target.mkdir()
    for rel in review["files_sha256"]:
        dest = target / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(root / rel, dest)
    if payload_files(target) != review["files_sha256"]:
        raise ValueError("LIC-02 staged resource hash mismatch")
    return {"status": "reviewed_prebuild_final_audit_required", "resource_path": "Contents/Resources/PumpViewerLicensing",
            "review_sha256": digest(root / "review.json"), "payload_file_count": len(review["files_sha256"])}


def verify_bundle(app: Path, root: Path) -> None:
    review = check_review(root)
    resources = app / "Contents/Resources"
    target = resources / "PumpViewerLicensing"
    if not target.is_dir() or target.is_symlink():
        raise ValueError("LIC-02 bundled notices missing")
    if payload_files(target) != review["files_sha256"]:
        raise ValueError("LIC-02 bundled notices differ from reviewed staging")
    record = json.loads((resources / "build-manifest.json").read_text(encoding="utf-8"))["lic02"]
    if record.get("review_sha256") != digest(root / "review.json"):
        raise ValueError("LIC-02 bundle review hash mismatch")


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("action", choices=("prepare", "owner-decisions", "freeze", "check", "verify-bundle"))
    p.add_argument("directory", type=Path)
    p.add_argument("--staging", type=Path)
    args = p.parse_args()
    if args.action == "prepare":
        prepare(args.directory)
    elif args.action == "owner-decisions":
        record_owner_decisions(args.directory)
    elif args.action == "freeze":
        freeze(args.directory)
    elif args.action == "verify-bundle":
        if args.staging is None:
            p.error("verify-bundle requires --staging")
        verify_bundle(args.directory, args.staging)
    else:
        check_review(args.directory)
    print(f"LIC-02 {args.action}: {args.directory}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
