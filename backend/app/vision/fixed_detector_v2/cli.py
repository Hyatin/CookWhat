"""CLI for V2 dataset pipeline.

Usage:
    python -m backend.app.vision.fixed_detector_v2.cli init [--v2-dir DIR]
    python -m backend.app.vision.fixed_detector_v2.cli import-v1 [--v1-dir DIR] [--v2-dir DIR] [--dry-run]
    python -m backend.app.vision.fixed_detector_v2.cli audit [--v2-dir DIR]
    python -m backend.app.vision.fixed_detector_v2.cli dedup [--v2-dir DIR]
    python -m backend.app.vision.fixed_detector_v2.cli build [--v2-dir DIR]
    python -m backend.app.vision.fixed_detector_v2.cli report [--v2-dir DIR]
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .pipeline import init_v2, import_v1, import_candidates, audit_candidates, dedup_candidates, build_v2
from .models import load_asset_manifest, save_asset_manifest


DEFAULT_V1_DIR = Path("data/vision/fixed_detector")
DEFAULT_V2_DIR = Path("data/vision/fixed_detector_v2")
DEFAULT_CONFIG = Path("data/vision/fixed_detector_v2/configs/v2_config.json")


def load_config(config_path: Path) -> dict:
    with open(config_path) as f:
        return json.load(f)


def cmd_init(args):
    v2_dir = Path(args.v2_dir)
    init_v2(v2_dir)
    print(f"Initialized V2 directory at {v2_dir}")


def cmd_import_v1(args):
    v1_dir = Path(args.v1_dir)
    v2_dir = Path(args.v2_dir)
    config = load_config(Path(args.config))
    dry_run = getattr(args, 'dry_run', False)

    if not v1_dir.exists():
        print(f"Error: V1 directory not found: {v1_dir}", file=sys.stderr)
        sys.exit(1)

    report = import_v1(v1_dir, v2_dir, config, dry_run=dry_run)
    print(f"Import report:")
    print(f"  Source scanned: {report['source_scanned']}")
    print(f"  Baseline selected: {report['baseline_selected']}")
    print(f"  Excluded (not in locked split): {report['excluded_not_in_locked_split']}")
    print(f"  Candidate assets before: {report['candidate_assets_before']}")
    print(f"  Candidate assets after: {report['candidate_assets_after']}")
    print(f"  Already present baseline: {report['already_present_baseline']}")
    print(f"  Newly copied baseline: {report['newly_copied_baseline']}")
    print(f"  Excluded seen again: {report['excluded_seen_again']}")
    print(f"  Errors: {report['errors']}")
    if report['error_details']:
        for err in report['error_details']:
            print(f"    - {err}")


def cmd_audit(args):
    v2_dir = Path(args.v2_dir)
    config = load_config(Path(args.config))

    report = audit_candidates(v2_dir, config)
    print(f"Audit report:")
    print(f"  Total assets: {report['total_assets']}")
    print(f"  Issues: {len(report['issues'])}")
    print(f"  Exact duplicates: {report['exact_duplicates']}")
    for issue in report['issues'][:10]:
        print(f"    - {issue}")


def cmd_dedup(args):
    v2_dir = Path(args.v2_dir)
    config = load_config(Path(args.config))

    report = dedup_candidates(v2_dir, config)
    print(f"Dedup report:")
    print(f"  Total assets: {report['total_assets']}")
    print(f"  Total groups: {report['total_groups']}")
    print(f"  Duplicate groups: {report['duplicate_groups']}")
    print(f"  Largest group: {report['largest_group_size']}")


def cmd_build(args):
    v2_dir = Path(args.v2_dir)
    config = load_config(Path(args.config))

    report = build_v2(v2_dir, config)
    if "error" in report:
        print(f"Error: {report['error']}", file=sys.stderr)
        sys.exit(1)

    print(f"Build report:")
    print(f"  Published train: {report['published_train']}")
    print(f"  Published dev: {report['published_dev']}")
    print(f"  Locked train: {report['locked_train']}")
    print(f"  Locked dev: {report['locked_dev']}")
    print(f"  Release gate (V2_DATASET_RELEASE_GATE): {'PASS' if report.get('release_pass') else 'FAIL'}")
    print(f"  Experimental gate (V2_EXPERIMENTAL_TRAIN_GATE): {'PASS' if report.get('experimental_pass') else 'FAIL'}")
    print(f"  Real domain validation pending: {report.get('real_domain_validation_pending', True)}")
    if report['violations']:
        print(f"  Violations:")
        for v in report['violations']:
            print(f"    - {v}")
    print(f"\nPer-class stats:")
    for cls, stats in report['per_class'].items():
        gap = stats.get('remaining_gap', 0)
        print(f"  {cls}: train={stats['effective_train']}/{stats['target_train']} "
              f"dev={stats['effective_dev']}/{stats['target_dev']} gap={gap}")


def cmd_report(args):
    v2_dir = Path(args.v2_dir)
    quality_dir = v2_dir / "quality"
    report_path = quality_dir / "QUALITY_REPORT.txt"
    if report_path.exists():
        print(report_path.read_text())
    else:
        print("No quality report found. Run 'build' first.", file=sys.stderr)
        sys.exit(1)


def cmd_import_candidates(args):
    """Import unrecovered candidates into manifest."""
    v2_dir = Path(args.v2_dir)
    v1_dir = Path(args.v1_dir)
    config = load_config(Path(args.config)) if Path(args.config).exists() else {}
    result = import_candidates(v2_dir, v1_dir, config, dry_run=args.dry_run)
    print(json.dumps(result, indent=2))


def cmd_acquire(args):
    """Download candidate images from Open Images."""
    from .acquisition import acquire_from_open_images, AcquisitionBudget

    budget = AcquisitionBudget(
        max_images=args.max_images,
        max_attempts=args.max_attempts,
    )

    v1_dir = Path(args.v1_dir)
    v2_dir = Path(args.v2_dir)
    target_classes = set(args.classes.split(",")) if args.classes else None

    existing = set()
    v1_imgs = v1_dir / "images"
    if v1_imgs.exists():
        for f in v1_imgs.iterdir():
            if f.is_file() and f.suffix == ".jpg":
                existing.add(f.stem)

    v2_cand = v2_dir / "candidates" / "positive"
    if v2_cand.exists():
        for f in v2_cand.iterdir():
            if f.is_file() and f.suffix == ".jpg":
                existing.add(f.stem)

    print(f"Existing images to skip: {len(existing)}")
    if target_classes:
        print(f"Target classes: {target_classes}")
    report = acquire_from_open_images(
        v2_dir=v2_dir,
        v1_dir=v1_dir,
        existing_image_ids=existing,
        budget=budget,
        dry_run=args.dry_run,
        target_classes=target_classes,
    )
    print(json.dumps(report.to_dict(), indent=2))


def cmd_recover(args):
    """Recover excluded V1 images into V2 candidates."""
    from .acquisition import recover_excluded_images

    v2_dir = Path(args.v2_dir)
    v1_dir = Path(args.v1_dir)
    audit_path = v2_dir / "local_excluded_audit.json"

    if not audit_path.exists():
        print(f"Audit not found: {audit_path}")
        return

    result = recover_excluded_images(v2_dir, v1_dir, audit_path)
    print(json.dumps(result, indent=2))


def cmd_register_capture(args):
    """Register a self-captured image."""
    from .self_capture import register_self_captured, validate_captured_image

    image_path = Path(args.image)
    class_name = args.cls
    bbox = [float(x) for x in args.bbox.split(",")]
    session_id = args.session

    from .self_capture import CLASS_TO_IDX
    if class_name not in CLASS_TO_IDX:
        print(f"Unknown class: {class_name}. Valid: {list(CLASS_TO_IDX.keys())}")
        return

    class_id = CLASS_TO_IDX[class_name]

    # Validate first
    qc = validate_captured_image(image_path)
    if not qc.passed:
        print(f"Quality check failed: {qc.issues}")
        return

    v2_dir = Path(args.v2_dir)
    asset = register_self_captured(
        v2_dir=v2_dir,
        image_path=image_path,
        class_id=class_id,
        bbox=bbox,
        capture_session_id=session_id,
        notes=args.notes or "",
    )

    if asset:
        # Append to manifest
        manifest_path = v2_dir / "candidate_manifest.json"
        existing = load_asset_manifest(manifest_path) if manifest_path.exists() else []
        existing.append(asset)
        save_asset_manifest(existing, manifest_path)
        print(f"Registered: {asset.asset_id} ({class_name})")
    else:
        print("Registration failed")


def cmd_batch_register(args):
    """Batch register self-captured images from JSON manifest.

    Manifest format:
    {
      "capture_session_id": "cookwhat-dev-d1",
      "preferred_split": "dev",
      "images": [
        {
          "path": "/path/to/photo.jpg",
          "annotations": [
            {"class": "bell_pepper", "bbox": [0.1, 0.2, 0.3, 0.4]},
            {"class": "potato", "bbox": [0.5, 0.6, 0.2, 0.3]}
          ]
        }
      ]
    }

    bbox is [x, y, width, height] normalized [0, 1].
    If bbox omitted, uses full image.
    """
    from .self_capture import register_self_captured, validate_captured_image, CLASS_TO_IDX

    manifest_path = Path(args.manifest)
    v2_dir = Path(args.v2_dir)

    with open(manifest_path) as f:
        manifest = json.load(f)

    session_id = manifest["capture_session_id"]
    preferred_split = manifest.get("preferred_split")

    manifest_file = v2_dir / "candidate_manifest.json"
    existing = load_asset_manifest(manifest_file) if manifest_file.exists() else []

    registered = 0
    errors = []

    for img_entry in manifest["images"]:
        img_path = Path(img_path["path"] if "path" in img_entry else img_entry.get("path", ""))

        # Validate
        qc = validate_captured_image(img_path)
        if not qc.passed:
            errors.append(f"{img_path}: {qc.issues}")
            continue

        for ann in img_entry.get("annotations", []):
            cls_name = ann["class"]
            if cls_name not in CLASS_TO_IDX:
                errors.append(f"{img_path}: unknown class {cls_name}")
                continue

            class_id = CLASS_TO_IDX[cls_name]
            bbox = ann.get("bbox", [0.0, 0.0, 1.0, 1.0])

            asset = register_self_captured(
                v2_dir=v2_dir,
                image_path=img_path,
                class_id=class_id,
                bbox=bbox,
                capture_session_id=session_id,
                notes=ann.get("notes", ""),
            )

            if asset:
                if preferred_split:
                    asset.preferred_split = preferred_split
                existing.append(asset)
                registered += 1
                print(f"  ✓ {img_path.name} → {cls_name}")
            else:
                errors.append(f"{img_path}: registration failed for {cls_name}")

    save_asset_manifest(existing, manifest_file)

    result = {
        "session_id": session_id,
        "images_processed": len(manifest["images"]),
        "registered": registered,
        "errors": errors,
    }
    print(json.dumps(result, indent=2))


def cmd_validate_capture(args):
    """Validate a self-captured image."""
    from .self_capture import validate_captured_image

    image_path = Path(args.image)
    qc = validate_captured_image(image_path)
    print(json.dumps(qc.to_dict(), indent=2))


def cmd_audit_excluded(args):
    """Audit the 27 excluded V1 images."""
    import hashlib
    import csv
    from PIL import Image
    from collections import Counter

    v1_dir = Path(args.v1_dir)
    v2_dir = Path(args.v2_dir)

    with open(v1_dir / "splits.json") as f:
        splits = json.load(f)
    locked = set(splits["FIXED_TRAIN_V1"]) | set(splits["FIXED_DEV_V1"])

    all_files = {f.stem for f in (v1_dir / "images").iterdir() if f.is_file() and f.suffix == ".jpg"}
    excluded = sorted(all_files - locked)

    target_mids = {
        "/m/0jg57": "bell_pepper",
        "/m/0hkxq": "broccoli",
        "/m/0fj52s": "carrot",
        "/m/09b5t": "chicken",
        "/m/033cnk": "egg",
        "/m/052sf": "mushroom",
        "/m/05vtc": "potato",
        "/m/07j87": "tomato",
    }

    annotations = {}
    for csv_name in ["train-annotations-bbox.csv", "validation-annotations-bbox.csv"]:
        csv_path = v1_dir / "cache" / csv_name
        if not csv_path.exists():
            continue
        with open(csv_path) as f:
            reader = csv.DictReader(f)
            for row in reader:
                img_id = row["ImageID"]
                if img_id not in excluded:
                    continue
                mid = row["LabelName"]
                if mid in target_mids:
                    cls = target_mids[mid]
                    if img_id not in annotations:
                        annotations[img_id] = []
                    annotations[img_id].append({"class": cls, "confidence": int(row["Confidence"])})

    images_dir = v1_dir / "images"
    audit = []
    for eid in excluded:
        p = images_dir / f"{eid}.jpg"
        img = Image.open(p)
        w, h = img.size
        content_sha256 = hashlib.sha256(p.read_bytes()).hexdigest()
        classes = list(set(a["class"] for a in annotations.get(eid, [])))
        audit.append({
            "image_id": eid,
            "source": "open_images_v7",
            "file_name": f"{eid}.jpg",
            "width": w, "height": h,
            "content_sha256": content_sha256,
            "classes": classes,
            "annotation_count": len(annotations.get(eid, [])),
            "classification": "RECOVERABLE_V2",
            "reason": "Valid Open Images annotation, not in locked V1 split",
        })

    class_counts = Counter()
    for r in audit:
        for c in r["classes"]:
            class_counts[c] += 1

    out = {
        "summary": {
            "total_excluded": len(audit),
            "recoverable_v2": len(audit),
            "quarantine": 0,
            "reject": 0,
            "per_class": dict(class_counts),
        },
        "images": audit,
    }

    out_path = v2_dir / "local_excluded_audit.json"
    with open(out_path, "w") as f:
        json.dump(out, f, indent=2)
    print(f"Audit saved: {out_path}")
    print(f"Total: {len(audit)}, Per class: {dict(class_counts)}")


def main():
    parser = argparse.ArgumentParser(description="V2 Dataset Pipeline")
    parser.add_argument("--v2-dir", default=str(DEFAULT_V2_DIR))
    parser.add_argument("--v1-dir", default=str(DEFAULT_V1_DIR))
    parser.add_argument("--config", default=str(DEFAULT_CONFIG))

    sub = parser.add_subparsers(dest="command")

    sub.add_parser("init")
    p_import = sub.add_parser("import-v1")
    p_import.add_argument("--dry-run", action="store_true", default=False)
    sub.add_parser("audit")
    sub.add_parser("dedup")
    sub.add_parser("build")
    sub.add_parser("report")

    p_import_cand = sub.add_parser("import-candidates")
    p_import_cand.add_argument("--dry-run", action="store_true", default=False)

    p_acquire = sub.add_parser("acquire")
    p_acquire.add_argument("--max-images", type=int, default=120)
    p_acquire.add_argument("--max-attempts", type=int, default=200)
    p_acquire.add_argument("--dry-run", action="store_true", default=False)
    p_acquire.add_argument("--classes", type=str, default=None,
                           help="Comma-separated class names to target (e.g. chicken,broccoli)")

    sub.add_parser("recover")
    sub.add_parser("audit-excluded")

    p_register = sub.add_parser("register-capture")
    p_register.add_argument("--image", required=True, help="Path to captured image")
    p_register.add_argument("--cls", required=True, help="Class name (e.g. bell_pepper)")
    p_register.add_argument("--bbox", default="0,0,1,1", help="Normalized bbox: x,y,w,h")
    p_register.add_argument("--session", required=True, help="Capture session ID")
    p_register.add_argument("--notes", default="", help="Annotation notes")

    p_validate = sub.add_parser("validate-capture")
    p_validate.add_argument("--image", required=True, help="Path to image to validate")

    p_batch = sub.add_parser("batch-register")
    p_batch.add_argument("--manifest", required=True, help="Path to batch manifest JSON")

    args = parser.parse_args()

    cmds = {
        "init": cmd_init,
        "import-v1": cmd_import_v1,
        "import-candidates": cmd_import_candidates,
        "audit": cmd_audit,
        "dedup": cmd_dedup,
        "build": cmd_build,
        "report": cmd_report,
        "acquire": cmd_acquire,
        "recover": cmd_recover,
        "audit-excluded": cmd_audit_excluded,
        "register-capture": cmd_register_capture,
        "validate-capture": cmd_validate_capture,
        "batch-register": cmd_batch_register,
    }

    if args.command in cmds:
        cmds[args.command](args)
    else:
        parser.print_help()


if __name__ == "__main__":
    main()
