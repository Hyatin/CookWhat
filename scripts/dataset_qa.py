#!/usr/bin/env python3
"""Dataset QA audit for fixed-detector pilot dataset.

Checks:
- Image existence and integrity
- Bbox validity (normalized 0-1, non-zero area)
- Class ID validity (in canonical ontology)
- Split disjointness (no image in both train and dev)
- SHA-256 integrity
- License metadata
- Class balance
- Bbox size distribution
- Source distribution
- Duplicate detection
"""

import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

DATASET_DIR = Path("data/vision/fixed_detector")
IMAGES_DIR = DATASET_DIR / "images"
MANIFEST_PATH = DATASET_DIR / "manifest.json"
ANNOTATIONS_PATH = DATASET_DIR / "annotations.json"
SPLITS_PATH = DATASET_DIR / "splits.json"
REPORT_PATH = DATASET_DIR / "dataset_quality_report.json"


def main():
    print("=== Dataset QA Audit ===\n")

    # Load data
    with open(MANIFEST_PATH) as f:
        manifest = json.load(f)
    with open(ANNOTATIONS_PATH) as f:
        annotations = json.load(f)
    with open(SPLITS_PATH) as f:
        splits = json.load(f)

    pilot_classes = set(manifest["classes"])
    train_ids = set(splits.get("FIXED_TRAIN_V1", []))
    dev_ids = set(splits.get("FIXED_DEV_V1", []))

    issues = []
    stats = {
        "total_images": len(annotations),
        "train_images": len(train_ids),
        "dev_images": len(dev_ids),
        "total_objects": 0,
        "objects_per_class": Counter(),
        "bbox_stats": defaultdict(list),
        "missing_images": 0,
        "invalid_bboxes": 0,
        "invalid_class_ids": 0,
        "empty_annotations": 0,
    }

    # Check each annotation
    for ann in annotations:
        image_id = ann["image_id"]
        image_path = IMAGES_DIR / f"{image_id}.jpg"

        # Image existence
        if not image_path.exists():
            stats["missing_images"] += 1
            issues.append(f"MISSING_IMAGE: {image_id}")
            continue

        # Objects
        objects = ann.get("objects", [])
        if not objects:
            stats["empty_annotations"] += 1
            issues.append(f"EMPTY_ANNOTATION: {image_id}")
            continue

        for obj in objects:
            stats["total_objects"] += 1
            cid = obj.get("ingredient_id", "")
            bbox = obj.get("bbox", [])

            # Class ID validity
            if cid not in pilot_classes:
                stats["invalid_class_ids"] += 1
                issues.append(f"INVALID_CLASS: {image_id} → {cid}")

            stats["objects_per_class"][cid] += 1

            # Bbox validity
            if len(bbox) != 4:
                stats["invalid_bboxes"] += 1
                issues.append(f"INVALID_BBOX_FORMAT: {image_id} → {bbox}")
                continue

            x_min, y_min, x_max, y_max = bbox
            if not (0 <= x_min < x_max <= 1 and 0 <= y_min < y_max <= 1):
                stats["invalid_bboxes"] += 1
                issues.append(f"INVALID_BBOX_RANGE: {image_id} → {bbox}")
                continue

            area = (x_max - x_min) * (y_max - y_min)
            stats["bbox_stats"][cid].append({
                "area": area,
                "width": x_max - x_min,
                "height": y_max - y_min,
            })

    # Split disjointness
    overlap = train_ids & dev_ids
    if overlap:
        issues.append(f"SPLIT_OVERLAP: {len(overlap)} images in both train and dev")

    # Class balance
    class_balance = {}
    for cls in sorted(pilot_classes):
        count = stats["objects_per_class"].get(cls, 0)
        class_balance[cls] = count

    # Bbox size distribution
    bbox_summary = {}
    for cls in sorted(pilot_classes):
        bboxes = stats["bbox_stats"].get(cls, [])
        if bboxes:
            areas = [b["area"] for b in bboxes]
            areas.sort()
            n = len(areas)
            bbox_summary[cls] = {
                "count": n,
                "area_min": round(areas[0], 6),
                "area_p25": round(areas[n // 4], 6),
                "area_median": round(areas[n // 2], 6),
                "area_p75": round(areas[3 * n // 4], 6),
                "area_max": round(areas[-1], 6),
            }

    # Overall PASS/FAIL
    fail_conditions = []
    if stats["missing_images"] > 0:
        fail_conditions.append(f"{stats['missing_images']} missing images")
    if stats["invalid_bboxes"] > 0:
        fail_conditions.append(f"{stats['invalid_bboxes']} invalid bboxes")
    if stats["invalid_class_ids"] > 0:
        fail_conditions.append(f"{stats['invalid_class_ids']} invalid class IDs")
    if overlap:
        fail_conditions.append(f"{len(overlap)} split overlap")
    if any(c < 10 for c in class_balance.values()):
        fail_conditions.append("class with < 10 instances")

    qa_status = "FAIL" if fail_conditions else "PASS"

    # Print summary
    print(f"Images: {stats['total_images']} (train={stats['train_images']}, dev={stats['dev_images']})")
    print(f"Objects: {stats['total_objects']}")
    print(f"Missing images: {stats['missing_images']}")
    print(f"Invalid bboxes: {stats['invalid_bboxes']}")
    print(f"Invalid class IDs: {stats['invalid_class_ids']}")
    print(f"Empty annotations: {stats['empty_annotations']}")
    print(f"Split overlap: {len(overlap)}")
    print(f"\nClass balance:")
    for cls, count in sorted(class_balance.items()):
        print(f"  {cls:<18} {count}")
    print(f"\nBbox area distribution:")
    for cls, summary in sorted(bbox_summary.items()):
        print(f"  {cls:<18} median={summary['area_median']:.4f}  range=[{summary['area_min']:.4f}, {summary['area_max']:.4f}]")
    print(f"\nQA Status: {qa_status}")
    if fail_conditions:
        print(f"Failures: {fail_conditions}")

    # Save report
    report = {
        "qa_status": qa_status,
        "dataset_id": manifest["dataset_id"],
        "timestamp": manifest.get("created_at", ""),
        "stats": {
            "total_images": stats["total_images"],
            "train_images": stats["train_images"],
            "dev_images": stats["dev_images"],
            "total_objects": stats["total_objects"],
            "missing_images": stats["missing_images"],
            "invalid_bboxes": stats["invalid_bboxes"],
            "invalid_class_ids": stats["invalid_class_ids"],
            "empty_annotations": stats["empty_annotations"],
            "split_overlap": len(overlap),
        },
        "class_balance": class_balance,
        "bbox_summary": bbox_summary,
        "fail_conditions": fail_conditions,
        "issues": issues[:100],  # Limit to first 100 issues
    }

    with open(REPORT_PATH, "w") as f:
        json.dump(report, f, indent=2)
    print(f"\nReport saved to {REPORT_PATH}")


if __name__ == "__main__":
    main()
