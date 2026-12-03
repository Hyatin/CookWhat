"""Main V2 dataset pipeline orchestrator.

Commands: init, import-v1, audit, dedup, group, split, build, report.
All operations are deterministic and idempotent.
"""

from __future__ import annotations

import hashlib
import json
import shutil
from pathlib import Path
from typing import Optional

from PIL import Image

from .hashing import compute_sha256, compute_phash
from .grouper import build_groups, get_group_members
from .splitter import deterministic_split, verify_split_constraints
from .gates import run_all_gates, run_experimental_train_gate, save_quality_report
from .models import (
    CanonicalAssetRecord, Provenance, Annotation,
    ProvenanceStatus, LicenseStatus, SplitName,
    compute_asset_id, load_asset_manifest, save_asset_manifest,
)

# Canonical class map (must match V1 exactly)
CLASSES = ["bell_pepper", "broccoli", "carrot", "chicken", "egg", "mushroom", "potato", "tomato"]
CLASS_TO_IDX = {c: i for i, c in enumerate(CLASSES)}


def init_v2(v2_dir: Path) -> None:
    """Initialize V2 directory structure."""
    dirs = [
        v2_dir / "candidates" / "positive",
        v2_dir / "candidates" / "negative",
        v2_dir / "candidates" / "quarantine",
        v2_dir / "images" / "train",
        v2_dir / "images" / "dev",
        v2_dir / "images" / "hard_negatives",
        v2_dir / "annotations",
        v2_dir / "splits",
        v2_dir / "quality",
        v2_dir / "configs",
        v2_dir / "scripts",
        v2_dir / "docs",
    ]
    for d in dirs:
        d.mkdir(parents=True, exist_ok=True)
        gitkeep = d / ".gitkeep"
        if not any(d.iterdir()) or not gitkeep.exists():
            gitkeep.touch()


def import_v1(
    v1_dir: Path,
    v2_dir: Path,
    config: dict,
    dry_run: bool = False,
) -> dict:
    """Import V1 assets into V2 candidate pool.

    - Byte-for-byte copy images to candidates/positive/
    - Create CanonicalAssetRecord for each image
    - Convert normalized bboxes to COCO pixel-space
    - Set split_lock=true for all V1 assets
    - Mark provenance_status=legacy_unverified for all V1 assets

    Counter contract:
      source_scanned: total V1 images on disk
      baseline_selected: images in locked V1 split (train + dev)
      excluded_not_in_locked_split: images NOT in locked split
      candidate_assets_before: manifest count before this run
      candidate_assets_after: manifest count after this run
      already_present_baseline: baseline assets already in manifest
      newly_copied_baseline: baseline assets copied this run
      excluded_seen_again: excluded images seen during scan

    Returns import report dict.
    """
    v1_ann_path = v1_dir / "annotations.json"
    v1_spl_path = v1_dir / "splits.json"
    v1_img_dir = v1_dir / "images"

    # Load V1 data
    with open(v1_ann_path) as f:
        v1_annotations = json.load(f)
    with open(v1_spl_path) as f:
        v1_splits = json.load(f)

    # Build split lookup
    split_lookup: dict[str, str] = {}
    for split_name, image_ids in v1_splits.items():
        split = "train" if "TRAIN" in split_name else "dev"
        for iid in image_ids:
            split_lookup[iid] = split

    # Build annotation lookup
    ann_lookup: dict[str, list] = {}
    for record in v1_annotations:
        ann_lookup[record["image_id"]] = record.get("objects", [])

    # Process each V1 image
    assets: list[CanonicalAssetRecord] = []
    newly_copied = 0
    error_count = 0
    errors = []

    source_scanned = 0
    baseline_selected = 0
    excluded_seen_again = 0

    candidate_dir = v2_dir / "candidates" / "positive"

    # Load existing manifest for idempotency check
    existing_manifest_path = v2_dir / "candidate_manifest.json"
    existing_assets_map: dict[str, CanonicalAssetRecord] = {}
    candidate_assets_before = 0
    if existing_manifest_path.exists() and not dry_run:
        existing_assets_list = load_asset_manifest(existing_manifest_path)
        candidate_assets_before = len(existing_assets_list)
        existing_assets_map = {a.asset_id: a for a in existing_assets_list}

    already_present = 0

    for image_file in sorted(v1_img_dir.glob("*.jpg")):
        image_id = image_file.stem
        source_scanned += 1

        # Compute content hash
        content_sha256 = compute_sha256(image_file)

        # Get image dimensions
        try:
            with Image.open(image_file) as img:
                width, height = img.size
        except Exception as e:
            error_count += 1
            errors.append(f"{image_id}: {e}")
            continue

        # Get split — if not in locked split, it's excluded
        split = split_lookup.get(image_id)
        if not split:
            excluded_seen_again += 1
            continue

        baseline_selected += 1

        # Compute asset ID for idempotency check
        asset_id = compute_asset_id("open_images_v7", image_id, content_sha256)
        if asset_id in existing_assets_map:
            already_present += 1
            assets.append(existing_assets_map[asset_id])
            continue

        # Get annotations and convert to COCO pixel-space
        objects = ann_lookup.get(image_id, [])
        coco_annotations = []
        class_ids = set()

        for obj in objects:
            cls_name = obj.get("ingredient_id", "")
            cls_idx = CLASS_TO_IDX.get(cls_name)
            if cls_idx is None:
                continue
            class_ids.add(cls_idx)

            # Convert normalized [0,1] bbox to COCO pixel-space [x, y, w, h]
            norm_bbox = obj.get("bbox", [])  # [x1, y1, x2, y2] normalized
            if len(norm_bbox) == 4:
                x1, y1, x2, y2 = norm_bbox
                coco_x = x1 * width
                coco_y = y1 * height
                coco_w = (x2 - x1) * width
                coco_h = (y2 - y1) * height
                area = coco_w * coco_h
                coco_annotations.append(Annotation(
                    category_id=cls_idx,
                    bbox=[coco_x, coco_y, coco_w, coco_h],
                    area=area,
                ))

        # Compute pHash
        try:
            perceptual_hash = compute_phash(image_file)
        except Exception:
            perceptual_hash = "0" * 16

        # Copy image to candidates
        dest_path = candidate_dir / f"{asset_id}.jpg"
        if not dry_run:
            if not dest_path.exists():
                shutil.copy2(image_file, dest_path)
                newly_copied += 1

        # Create provenance
        # Open Images license semantics:
        # - Repository/code: Apache-2.0
        # - Annotations: CC-BY-4.0
        # - Images: CC-BY-2.0 (dataset-level claim, per-asset not verified)
        # No per-asset license metadata available locally => legacy_unverified
        provenance = Provenance(
            image_id=image_id,
            source_provider="open_images_v7",
            source_asset_id=image_id,
            source_url=f"https://storage.googleapis.com/openimages/v7/{image_id}.jpg",
            acquired_at="2026-08-21T00:00:00Z",
            license_id="CC-BY-2.0",
            license_name="Creative Commons Attribution 2.0",
            license_url="https://creativecommons.org/licenses/by/2.0/",
            license_recorded_at="2026-08-21T00:00:00Z",
            redistribution_allowed=True,
            derivative_allowed=True,
            commercial_use_allowed=True,
            usable_for_local_training=True,
            redistributable_with_dataset=False,  # Per-asset not verified
            domain="public",
            source_group_id=f"openimages_{image_id}",
            domain_group_id=f"openimages_{image_id}",
            content_sha256=content_sha256,
            perceptual_hash=perceptual_hash,
            provenance_status=ProvenanceStatus.LEGACY_UNVERIFIED.value,
            license_status=LicenseStatus.UNKNOWN_LEGACY.value,
            source_dataset_reported_license_id="CC-BY-2.0",
            asset_license_id=None,  # Per-asset not verified
            notes="Open Images default image license CC-BY-2.0; annotation license CC-BY-4.0. Per-asset not verified.",
        )

        # Create asset record
        asset = CanonicalAssetRecord(
            asset_id=asset_id,
            origin_dataset="fixed_detector_v1",
            original_file_name=f"{image_id}.jpg",
            candidate_path=str(dest_path) if not dry_run else None,
            width=width,
            height=height,
            positive_or_negative="positive",
            class_ids=sorted(class_ids),
            annotation_count=len(coco_annotations),
            annotations=coco_annotations,
            preferred_split=split,
            split_lock=True,
            provenance=provenance,
        )
        assets.append(asset)

    # Save manifest
    manifest_path = v2_dir / "candidate_manifest.json"
    if not dry_run:
        save_asset_manifest(assets, manifest_path)

    candidate_assets_after = len(assets)

    return {
        "source_scanned": source_scanned,
        "baseline_selected": baseline_selected,
        "excluded_not_in_locked_split": excluded_seen_again,
        "candidate_assets_before": candidate_assets_before,
        "candidate_assets_after": candidate_assets_after,
        "already_present_baseline": already_present,
        "newly_copied_baseline": newly_copied,
        "excluded_seen_again": excluded_seen_again,
        "errors": error_count,
        "error_details": errors[:10],
        "manifest_path": str(manifest_path),
    }


def import_candidates(
    v2_dir: Path,
    v1_dir: Path,
    config: dict,
    dry_run: bool = False,
) -> dict:
    """Import unrecovered candidate images into manifest.

    Scans candidates/positive/ for images not yet in the manifest,
    looks up their Open Images annotations, and creates asset records.

    Returns import report dict.
    """
    import csv

    candidate_dir = v2_dir / "candidates" / "positive"
    manifest_path = v2_dir / "candidate_manifest.json"

    # Load existing manifest
    existing_assets: list[CanonicalAssetRecord] = []
    existing_by_file: dict[str, CanonicalAssetRecord] = {}
    if manifest_path.exists():
        existing_assets = load_asset_manifest(manifest_path)
        existing_by_file = {a.original_file_name: a for a in existing_assets}

    # Find new images
    all_images = sorted(candidate_dir.glob("*.jpg"))
    new_images = [img for img in all_images if img.name not in existing_by_file]

    if not new_images:
        return {
            "total_candidates": len(all_images),
            "existing_in_manifest": len(existing_assets),
            "new_images": 0,
            "registered": 0,
        }

    # Load Open Images annotations from cache
    cache_dir = v1_dir / "cache"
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
    class_name_to_id = {name: idx for idx, name in enumerate(CLASSES)}

    # Build annotation lookup from CSVs
    oi_annotations: dict[str, list[dict]] = {}
    for csv_name in ["train-annotations-bbox.csv", "validation-annotations-bbox.csv"]:
        csv_path = cache_dir / csv_name
        if not csv_path.exists():
            continue
        with open(csv_path) as f:
            reader = csv.DictReader(f)
            for row in reader:
                mid = row.get("LabelName", "")
                if mid not in target_mids:
                    continue
                img_id = row.get("ImageID", "")
                conf = int(row.get("Confidence", "0"))
                if conf != 1:
                    continue
                cls = target_mids[mid]
                if img_id not in oi_annotations:
                    oi_annotations[img_id] = []
                oi_annotations[img_id].append({
                    "class": cls,
                    "bbox": [
                        float(row["XMin"]),
                        float(row["YMin"]),
                        float(row["XMax"]),
                        float(row["YMax"]),
                    ],
                })

    # Register new images
    registered = 0
    errors = []
    for img_path in new_images:
        image_id = img_path.stem

        try:
            with Image.open(img_path) as img:
                width, height = img.size
        except Exception as e:
            errors.append(f"{image_id}: {e}")
            continue

        content_sha256 = compute_sha256(img_path)
        perceptual_hash = compute_phash(img_path)

        # Get annotations
        oi_anns = oi_annotations.get(image_id, [])
        if not oi_anns:
            errors.append(f"{image_id}: no Open Images annotations found")
            continue

        # Build COCO annotations
        coco_annotations = []
        class_ids = set()
        for ann in oi_anns:
            cls = ann["class"]
            cls_id = class_name_to_id[cls]
            class_ids.add(cls_id)
            xn, yn, wn, hn = ann["bbox"]
            coco_annotations.append(Annotation(
                category_id=cls_id,
                bbox=[
                    round(xn * width),
                    round(yn * height),
                    round((wn - xn) * width),
                    round((hn - yn) * height),
                ],
                area=round((wn - xn) * width * (hn - yn) * height),
            ))

        asset_id = compute_asset_id("open_images_v7", image_id, content_sha256)

        provenance = Provenance(
            image_id=image_id,
            source_provider="open_images_v7",
            source_asset_id=image_id,
            source_url=f"https://storage.googleapis.com/openimages/v7/{image_id}.jpg",
            acquired_at="2026-08-21T00:00:00Z",
            license_id="CC-BY-2.0",
            license_name="Creative Commons Attribution 2.0",
            license_url="https://creativecommons.org/licenses/by/2.0/",
            license_recorded_at="2026-08-21T00:00:00Z",
            redistribution_allowed=True,
            derivative_allowed=True,
            commercial_use_allowed=True,
            usable_for_local_training=True,
            redistributable_with_dataset=False,
            domain="public",
            source_group_id=f"openimages_{image_id}",
            domain_group_id=f"openimages_{image_id}",
            content_sha256=content_sha256,
            perceptual_hash=perceptual_hash,
            provenance_status=ProvenanceStatus.LEGACY_UNVERIFIED.value,
            license_status=LicenseStatus.UNKNOWN_LEGACY.value,
            source_dataset_reported_license_id="CC-BY-2.0",
            asset_license_id=None,
            notes="Recovered from V1 excluded set. Open Images default license.",
        )

        asset = CanonicalAssetRecord(
            asset_id=asset_id,
            origin_dataset="fixed_detector_v1",
            original_file_name=img_path.name,
            candidate_path=str(img_path),
            width=width,
            height=height,
            positive_or_negative="positive",
            class_ids=sorted(class_ids),
            annotation_count=len(coco_annotations),
            annotations=coco_annotations,
            preferred_split=None,
            split_lock=False,
            provenance=provenance,
        )

        existing_assets.append(asset)
        registered += 1

    # Save updated manifest
    if not dry_run:
        save_asset_manifest(existing_assets, manifest_path)

    return {
        "total_candidates": len(all_images),
        "existing_in_manifest": len(existing_assets) - registered,
        "new_images": len(new_images),
        "registered": registered,
        "errors": errors,
        "manifest_path": str(manifest_path),
    }


def audit_candidates(v2_dir: Path, config: dict) -> dict:
    """Audit candidate pool for integrity issues.

    Returns audit report dict.
    """
    manifest_path = v2_dir / "candidate_manifest.json"
    if not manifest_path.exists():
        return {"error": "No candidate manifest found"}

    assets = load_asset_manifest(manifest_path)
    issues = []

    # Check each asset
    for asset in assets:
        # Check file exists
        if asset.candidate_path and not Path(asset.candidate_path).exists():
            issues.append(f"{asset.asset_id}: file missing at {asset.candidate_path}")

        # Check provenance
        if not asset.provenance:
            issues.append(f"{asset.asset_id}: missing provenance")
        else:
            # Check required provenance fields
            prov = asset.provenance
            if not prov.source_provider:
                issues.append(f"{asset.asset_id}: missing source_provider")
            if not prov.content_sha256:
                issues.append(f"{asset.asset_id}: missing content_sha256")
            if not prov.perceptual_hash:
                issues.append(f"{asset.asset_id}: missing perceptual_hash")

        # Check bbox validity (COCO pixel-space)
        for ann in asset.annotations:
            x, y, w, h = ann.bbox
            if x < 0 or y < 0 or w <= 0 or h <= 0:
                issues.append(f"{asset.asset_id}: invalid bbox {ann.bbox}")
            if x + w > asset.width + 1 or y + h > asset.height + 1:
                issues.append(f"{asset.asset_id}: bbox exceeds image bounds")

    # Check for exact duplicates
    hash_index: dict[str, list[str]] = {}
    for asset in assets:
        if asset.provenance:
            hash_index.setdefault(asset.provenance.content_sha256, []).append(asset.asset_id)
    duplicates = {h: aids for h, aids in hash_index.items() if len(aids) > 1}

    return {
        "total_assets": len(assets),
        "issues": issues,
        "exact_duplicates": len(duplicates),
        "duplicate_groups": {h: aids for h, aids in list(duplicates.items())[:5]},
    }


def dedup_candidates(v2_dir: Path, config: dict) -> dict:
    """Identify and report duplicates in candidate pool.

    Returns dedup report dict.
    """
    manifest_path = v2_dir / "candidate_manifest.json"
    if not manifest_path.exists():
        return {"error": "No candidate manifest found"}

    assets = load_asset_manifest(manifest_path)
    group_map = build_groups(assets, config.get("split_policy", {}).get("phash_distance_threshold", 6))
    group_members = get_group_members(assets, config.get("split_policy", {}).get("phash_distance_threshold", 6))

    # Identify duplicate groups
    dup_groups = {gid: members for gid, members in group_members.items() if len(members) > 1}

    report = {
        "total_assets": len(assets),
        "total_groups": len(group_members),
        "duplicate_groups": len(dup_groups),
        "largest_group_size": max(len(m) for m in group_members.values()) if group_members else 0,
        "groups": {gid: members for gid, members in list(dup_groups.items())[:10]},
    }

    # Save report
    quality_dir = v2_dir / "quality"
    quality_dir.mkdir(parents=True, exist_ok=True)
    with open(quality_dir / "duplicate_report.json", "w") as f:
        json.dump(report, f, indent=2)

    return report


def build_v2(v2_dir: Path, config: dict) -> dict:
    """Build V2 dataset from candidates.

    - Group candidates
    - Split deterministically
    - Run quality gates
    - Publish to images/{train,dev}

    Returns build report dict.
    """
    manifest_path = v2_dir / "candidate_manifest.json"
    if not manifest_path.exists():
        return {"error": "No candidate manifest found"}

    assets = load_asset_manifest(manifest_path)
    v1_dir = Path(config.get("base_path", "data/vision/fixed_detector"))

    # Build groups
    group_map = build_groups(assets, config.get("split_policy", {}).get("phash_distance_threshold", 6))

    # Assign group IDs to assets
    for asset in assets:
        asset.group_id = group_map.get(asset.asset_id)

    # Split
    split_result = deterministic_split(assets, config)

    # Verify constraints
    violations = verify_split_constraints(assets, split_result, config)

    # Run quality gates
    report = run_all_gates(
        assets=assets,
        split_train=split_result.train_ids,
        split_dev=split_result.dev_ids,
        config=config,
        v1_dir=v1_dir,
        group_map=group_map,
    )

    # Save quality report
    save_quality_report(report, v2_dir / "quality")

    # Save splits
    splits_dir = v2_dir / "splits"
    splits_dir.mkdir(parents=True, exist_ok=True)
    with open(splits_dir / "train_image_ids.json", "w") as f:
        json.dump(split_result.train_ids, f, indent=2)
    with open(splits_dir / "dev_image_ids.json", "w") as f:
        json.dump(split_result.dev_ids, f, indent=2)
    with open(splits_dir / "groups.json", "w") as f:
        json.dump(group_map, f, indent=2)

    # Publish images to final directories
    train_dir = v2_dir / "images" / "train"
    dev_dir = v2_dir / "images" / "dev"
    train_dir.mkdir(parents=True, exist_ok=True)
    dev_dir.mkdir(parents=True, exist_ok=True)

    published_train = 0
    published_dev = 0
    asset_by_id = {a.asset_id: a for a in assets}

    for aid in split_result.train_ids:
        asset = asset_by_id.get(aid)
        if asset and asset.candidate_path:
            src = Path(asset.candidate_path)
            if src.exists():
                dest = train_dir / f"{aid}.jpg"
                if not dest.exists():
                    shutil.copy2(src, dest)
                asset.published_path = str(dest)
                published_train += 1

    for aid in split_result.dev_ids:
        asset = asset_by_id.get(aid)
        if asset and asset.candidate_path:
            src = Path(asset.candidate_path)
            if src.exists():
                dest = dev_dir / f"{aid}.jpg"
                if not dest.exists():
                    shutil.copy2(src, dest)
                asset.published_path = str(dest)
                published_dev += 1

    # Save updated manifest
    save_asset_manifest(assets, manifest_path)

    # Save manifest.json
    manifest = {
        "dataset_id": config.get("dataset_id"),
        "version": config.get("version"),
        "classes": config.get("classes"),
        "class_count": config.get("class_count"),
        "train_count": len(split_result.train_ids),
        "dev_count": len(split_result.dev_ids),
        "hard_pass": report.hard_pass,
        "release_pass": report.release_pass,
        "experimental_pass": report.experimental_pass,
        "real_domain_validation_pending": report.real_domain_validation_pending,
        "locked_train": split_result.locked_train,
        "locked_dev": split_result.locked_dev,
    }
    with open(v2_dir / "manifest.json", "w") as f:
        json.dump(manifest, f, indent=2)

    # Per-class stats with acquisition gap
    per_class_report = {}
    for cls in config.get("classes", []):
        cls_idx = CLASS_TO_IDX[cls]
        train_count = sum(1 for aid in split_result.train_ids
                          if cls_idx in asset_by_id.get(aid, CanonicalAssetRecord(
                              asset_id="", origin_dataset="", original_file_name="")).class_ids)
        dev_count = sum(1 for aid in split_result.dev_ids
                        if cls_idx in asset_by_id.get(aid, CanonicalAssetRecord(
                            asset_id="", origin_dataset="", original_file_name="")).class_ids)
        target = config.get("acquisition_accounting", {}).get("per_class", {}).get(cls, {})
        per_class_report[cls] = {
            "locked_train": 0,
            "locked_dev": 0,
            "effective_train": train_count,
            "effective_dev": dev_count,
            "target_train": target.get("target_train", 40),
            "target_dev": target.get("target_dev", 12),
            "remaining_gap": max(0, target.get("target_train", 40) - train_count) + max(0, target.get("target_dev", 12) - dev_count),
        }

    return {
        "published_train": published_train,
        "published_dev": published_dev,
        "locked_train": split_result.locked_train,
        "locked_dev": split_result.locked_dev,
        "violations": violations,
        "hard_pass": report.hard_pass,
        "release_pass": report.release_pass,
        "experimental_pass": report.experimental_pass,
        "real_domain_validation_pending": report.real_domain_validation_pending,
        "per_class": per_class_report,
    }


def verify_bbox_roundtrip(
    v1_dir: Path,
    v2_manifest_path: Path,
    tolerance: float = 1e-4,
) -> dict:
    """Verify V1→V2 bbox round-trip integrity.

    Checks that all V1 normalized bboxes correctly convert to V2 COCO pixel-space
    and back, preserving class IDs, image associations, and annotation counts.

    Returns verification report dict with 'pass' bool and any mismatches.
    """
    v1_ann_path = v1_dir / "annotations.json"
    v1_spl_path = v1_dir / "splits.json"
    v1_img_dir = v1_dir / "images"

    # Load V1 data
    with open(v1_ann_path) as f:
        v1_annotations = json.load(f)
    with open(v1_spl_path) as f:
        v1_splits = json.load(f)

    # Build V1 split lookup
    v1_split_ids: set[str] = set()
    for ids in v1_splits.values():
        v1_split_ids.update(ids)

    # Build V1 annotation lookup
    v1_ann_lookup: dict[str, list] = {}
    for record in v1_annotations:
        v1_ann_lookup[record["image_id"]] = record.get("objects", [])

    # Load V2 manifest
    v2_assets = load_asset_manifest(v2_manifest_path)
    v2_by_original = {}
    for a in v2_assets:
        # Extract original image_id from original_file_name (e.g., "abc.jpg" -> "abc")
        oid = a.original_file_name.replace(".jpg", "")
        v2_by_original[oid] = a

    mismatches = []
    checked = 0

    for image_id in sorted(v1_split_ids):
        v1_objects = v1_ann_lookup.get(image_id, [])
        v2_asset = v2_by_original.get(image_id)

        if v2_asset is None:
            mismatches.append(f"{image_id}: not in V2 manifest")
            continue

        # Get image dimensions
        img_path = v1_img_dir / f"{image_id}.jpg"
        if not img_path.exists():
            mismatches.append(f"{image_id}: V1 image missing")
            continue

        with Image.open(img_path) as img:
            width, height = img.size

        # Verify dimensions match
        if v2_asset.width != width or v2_asset.height != height:
            mismatches.append(f"{image_id}: dimension mismatch V1={width}x{height} V2={v2_asset.width}x{v2_asset.height}")
            continue

        # Verify annotation count
        if len(v1_objects) != v2_asset.annotation_count:
            mismatches.append(f"{image_id}: annotation count V1={len(v1_objects)} V2={v2_asset.annotation_count}")
            continue

        # Verify each annotation
        for idx, obj in enumerate(v1_objects):
            cls_name = obj.get("ingredient_id", "")
            cls_idx = CLASSES.index(cls_name) if cls_name in CLASSES else -1

            if idx >= len(v2_asset.annotations):
                mismatches.append(f"{image_id}: ann {idx} missing in V2")
                break

            v2_ann = v2_asset.annotations[idx]

            # Class ID
            if cls_idx != v2_ann.category_id:
                mismatches.append(f"{image_id}: ann {idx} class V1={cls_idx} V2={v2_ann.category_id}")
                continue

            # Convert V1 normalized to expected pixel
            norm_bbox = obj.get("bbox", [])
            if len(norm_bbox) != 4:
                mismatches.append(f"{image_id}: ann {idx} invalid V1 bbox")
                continue

            x1, y1, x2, y2 = norm_bbox
            expected_x = x1 * width
            expected_y = y1 * height
            expected_w = (x2 - x1) * width
            expected_h = (y2 - y1) * height

            # Compare with V2 pixel bbox
            v2_x, v2_y, v2_w, v2_h = v2_ann.bbox
            if (abs(expected_x - v2_x) > tolerance or
                abs(expected_y - v2_y) > tolerance or
                abs(expected_w - v2_w) > tolerance or
                abs(expected_h - v2_h) > tolerance):
                mismatches.append(
                    f"{image_id}: ann {idx} bbox mismatch "
                    f"expected=[{expected_x:.2f},{expected_y:.2f},{expected_w:.2f},{expected_h:.2f}] "
                    f"v2=[{v2_x:.2f},{v2_y:.2f},{v2_w:.2f},{v2_h:.2f}]"
                )
                continue

            # Reverse round-trip: V2 pixel → normalized
            rt_x1 = v2_x / width
            rt_y1 = v2_y / height
            rt_x2 = (v2_x + v2_w) / width
            rt_y2 = (v2_y + v2_h) / height

            if (abs(rt_x1 - x1) > tolerance or
                abs(rt_y1 - y1) > tolerance or
                abs(rt_x2 - x2) > tolerance or
                abs(rt_y2 - y2) > tolerance):
                mismatches.append(
                    f"{image_id}: ann {idx} roundtrip mismatch "
                    f"v1=[{x1:.6f},{y1:.6f},{x2:.6f},{y2:.6f}] "
                    f"rt=[{rt_x1:.6f},{rt_y1:.6f},{rt_x2:.6f},{rt_y2:.6f}]"
                )

        checked += 1

    return {
        "pass": len(mismatches) == 0,
        "checked": checked,
        "total_v1": len(v1_split_ids),
        "mismatches": mismatches[:20],
        "mismatch_count": len(mismatches),
    }
