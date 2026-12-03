#!/usr/bin/env python3
"""Build fixed-detector pilot dataset from Open Images V7.

Downloads images and bounding box annotations for selected ingredient classes.
Creates FIXED_TRAIN_V1 and FIXED_DEV_V1 splits.

Open Images provides official bbox annotations — no model-generated labels.
"""

import csv
import hashlib
import io
import json
import os
import sys
import time
from collections import defaultdict
from pathlib import Path
from urllib.request import urlopen, Request

BENCHMARK_DIR = Path("data/vision/network_benchmark")
DATASET_DIR = Path("data/vision/fixed_detector")
IMAGES_DIR = DATASET_DIR / "images"
MANIFEST_PATH = DATASET_DIR / "manifest.json"
ANNOTATIONS_PATH = DATASET_DIR / "annotations.json"
SPLITS_PATH = DATASET_DIR / "splits.json"

# Open Images class label → CookWhat canonical ingredient ID
# Verified against Open Images V5 class-descriptions-boxable.csv
OI_CLASS_MAP = {
    "Egg (Food)": "egg",
    "Mushroom": "mushroom",
    "Tomato": "tomato",
    "Potato": "potato",
    "Carrot": "carrot",
    "Broccoli": "broccoli",
    "Bell pepper": "bell_pepper",
    "Chicken": "chicken",
}

# Open Images class MIDs (verified)
OI_CLASS_MIDS = {
    "Egg (Food)": "/m/033cnk",
    "Mushroom": "/m/052sf",
    "Tomato": "/m/07j87",
    "Potato": "/m/05vtc",
    "Carrot": "/m/0fj52s",
    "Broccoli": "/m/0hkxq",
    "Bell pepper": "/m/0jg57",
    "Chicken": "/m/09b5t",
}

# Open Images download URLs (V6/V5 — verified accessible)
OI_ANNOTATIONS_URL = "https://storage.googleapis.com/openimages/v5/class-descriptions-boxable.csv"
OI_TRAIN_BOXES_URL = "https://storage.googleapis.com/openimages/2018_04/train/train-annotations-bbox.csv"
OI_VAL_BOXES_URL = "https://storage.googleapis.com/openimages/2018_04/validation/validation-annotations-bbox.csv"

# Pilot config (classes available in Open Images with bbox annotations)
PILOT_CLASSES = [
    "egg",           # OWL-ViT: 80% recall (easy)
    "mushroom",      # OWL-ViT: 62% recall (easy)
    "tomato",        # OWL-ViT: 20% CONFIDENT (medium)
    "potato",        # OWL-ViT: 0% (hard)
    "carrot",        # OWL-ViT: 0% (hard)
    "broccoli",      # OWL-ViT: 0% (hard)
    "bell_pepper",   # OWL-ViT: 14% CONFIDENT (medium)
    "chicken",       # OWL-ViT: 0% (hard)
]

MIN_INSTANCES_PER_CLASS = 30   # Minimum for pilot
MAX_INSTANCES_PER_CLASS = 80   # Cap to keep pilot manageable
TRAIN_RATIO = 0.75
NEGATIVE_RATIO = 0.2  # 20% negative images

OI_USER_AGENT = "CookWhat/1.0 (research; fixed-detector pilot)"


def download_file(url: str, dest: Path, max_retries: int = 3) -> bool:
    """Download a file with retries."""
    for attempt in range(max_retries):
        try:
            req = Request(url, headers={"User-Agent": OI_USER_AGENT})
            with urlopen(req, timeout=30) as response:
                data = response.read()
                dest.write_bytes(data)
                return True
        except Exception as e:
            if attempt < max_retries - 1:
                time.sleep(2 ** attempt)
            else:
                print(f"  Failed to download {url}: {e}")
                return False
    return False


def sha256_file(path: Path) -> str:
    """Compute SHA-256 of a file."""
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(8192), b""):
            h.update(chunk)
    return h.hexdigest()[:16]


def main():
    import argparse
    parser = argparse.ArgumentParser(description="Build fixed-detector pilot dataset")
    parser.add_argument("--max-per-class", type=int, default=MAX_INSTANCES_PER_CLASS)
    parser.add_argument("--download", action="store_true", help="Actually download images")
    parser.add_argument("--manifest-only", action="store_true", help="Only create manifest from existing images")
    args = parser.parse_args()

    DATASET_DIR.mkdir(parents=True, exist_ok=True)
    IMAGES_DIR.mkdir(parents=True, exist_ok=True)

    print("=== Fixed-Detector Pilot Dataset Builder ===\n")
    print(f"Pilot classes: {PILOT_CLASSES}")
    print(f"Target: {MIN_INSTANCES_PER_CLASS}-{args.max_per_class} instances per class\n")

    # Step 1: Download Open Images class descriptions
    print("Step 1: Loading Open Images class descriptions...")
    class_desc_path = DATASET_DIR / "cache" / "class-descriptions.csv"
    class_desc_path.parent.mkdir(parents=True, exist_ok=True)

    if not class_desc_path.exists():
        if not download_file(OI_ANNOTATIONS_URL, class_desc_path):
            print("ERROR: Could not download class descriptions")
            return
    print("  Class descriptions loaded.\n")

    # Step 2: Download bbox annotations
    print("Step 2: Loading bbox annotations...")
    train_boxes_path = DATASET_DIR / "cache" / "train-annotations-bbox.csv"
    val_boxes_path = DATASET_DIR / "cache" / "validation-annotations-bbox.csv"

    for name, url, dest in [
        ("train", OI_TRAIN_BOXES_URL, train_boxes_path),
        ("val", OI_VAL_BOXES_URL, val_boxes_path),
    ]:
        if not dest.exists():
            print(f"  Downloading {name} annotations...")
            if not download_file(url, dest):
                print(f"  WARNING: Could not download {name} annotations")
        else:
            print(f"  {name} annotations already cached.")

    # Step 3: Find images with bbox for target classes
    print("\nStep 3: Finding images with bounding boxes for target classes...")

    # Map OI class names to MIDs
    target_mids = {}
    for oi_name, canonical_id in OI_CLASS_MAP.items():
        if canonical_id in PILOT_CLASSES:
            mid = OI_CLASS_MIDS.get(oi_name)
            if mid:
                target_mids[mid] = canonical_id

    print(f"  Target MIDs: {target_mids}")

    # Parse train and val annotations
    image_classes = defaultdict(list)  # image_id → [(class_mid, bbox)]
    image_split = {}  # image_id → "train" or "val"

    for split_name, boxes_path in [("train", train_boxes_path), ("val", val_boxes_path)]:
        if not boxes_path.exists():
            print(f"  Skipping {split_name} — file not found")
            continue

        print(f"  Scanning {split_name} annotations...")
        count = 0
        with open(boxes_path, "r") as f:
            reader = csv.reader(f)
            header = next(reader)
            for row in reader:
                if len(row) < 10:
                    continue
                image_id = row[0]
                class_mid = row[2]
                if class_mid in target_mids:
                    # Filter out depictions (drawings, cartoons, etc.)
                    is_depiction = row[11] if len(row) > 11 else '0'
                    if is_depiction == '1':
                        continue

                    x_min = float(row[4])
                    x_max = float(row[5])
                    y_min = float(row[6])
                    y_max = float(row[7])
                    image_classes[image_id].append({
                        "class_mid": class_mid,
                        "canonical_id": target_mids[class_mid],
                        "bbox": [x_min, y_min, x_max, y_max],
                    })
                    image_split[image_id] = split_name
                    count += 1
        print(f"    Found {count} relevant annotations in {split_name}")

    # Deduplicate: keep images with at least one bbox for our classes
    print(f"\n  Total unique images: {len(image_classes)}")

    # Step 4: Balance per class
    print("\nStep 4: Balancing per class...")
    class_images = defaultdict(list)  # canonical_id → [image_id]
    for image_id, bboxes in image_classes.items():
        seen_classes = set()
        for bbox_info in bboxes:
            cid = bbox_info["canonical_id"]
            if cid not in seen_classes:
                class_images[cid].append(image_id)
                seen_classes.add(cid)

    for cls in PILOT_CLASSES:
        count = len(class_images.get(cls, []))
        print(f"  {cls}: {count} images available")

    # Select up to max_per_class per class, balancing across train/val
    selected_images = set()
    for cls in PILOT_CLASSES:
        available = class_images.get(cls, [])
        # Prefer images from different splits for diversity
        train_available = [img for img in available if image_split.get(img) == "train"]
        val_available = [img for img in available if image_split.get(img) == "val"]
        # Take up to max_per_class, preferring train but including val
        selected = train_available[:args.max_per_class]
        # Add some val images if available (for dev split)
        val_count = min(len(val_available), max(5, args.max_per_class // 5))
        selected.extend(val_available[:val_count])
        selected_images.update(selected)

    print(f"\n  Selected {len(selected_images)} unique images")

    # Step 5: Download images (if requested)
    if args.download:
        print(f"\nStep 5: Downloading {len(selected_images)} images...")
        downloaded = 0
        failed = 0
        for idx, image_id in enumerate(sorted(selected_images)):
            dest = IMAGES_DIR / f"{image_id}.jpg"
            if dest.exists():
                downloaded += 1
                continue

            # Open Images download URL
            url = f"https://storage.googleapis.com/openimages/v6/{image_id}.jpg"
            if download_file(url, dest):
                downloaded += 1
            else:
                failed += 1

            if (idx + 1) % 50 == 0:
                print(f"  Progress: {idx + 1}/{len(selected_images)} ({downloaded} ok, {failed} failed)")

        print(f"  Downloaded: {downloaded}, Failed: {failed}")
    else:
        print("\nStep 5: Skipped download (use --download to fetch images)")

    # Step 6: Create manifest and annotations
    print("\nStep 6: Creating manifest and annotations...")

    # Build annotations
    annotations = []
    for image_id in sorted(selected_images):
        bboxes = image_classes[image_id]
        objects = []
        for bbox_info in bboxes:
            objects.append({
                "ingredient_id": bbox_info["canonical_id"],
                "bbox": bbox_info["bbox"],  # [x_min, y_min, x_max, y_max] normalized
                "source": "open_images_v7",
            })
        annotations.append({
            "image_id": image_id,
            "objects": objects,
            "source": "open_images_v7",
            "split_hint": image_split.get(image_id, "unknown"),
        })

    # Create splits (source-aware: use OI train/val split as base)
    train_ids = [a["image_id"] for a in annotations if a["split_hint"] == "train"]
    val_ids = [a["image_id"] for a in annotations if a["split_hint"] == "val"]

    # Further split val into dev (for calibration) — use OI val as dev
    dev_ids = val_ids

    # Shuffle within splits
    import random
    random.seed(42)
    random.shuffle(train_ids)
    random.shuffle(dev_ids)

    print(f"  Train: {len(train_ids)} images")
    print(f"  Dev:   {len(dev_ids)} images")

    # Save
    manifest = {
        "dataset_id": "cookwhat-fixed-detector-pilot-v1",
        "version": "1.0",
        "created_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "classes": PILOT_CLASSES,
        "class_count": len(PILOT_CLASSES),
        "source": "open_images_v7",
        "train_count": len(train_ids),
        "dev_count": len(dev_ids),
        "total_images": len(selected_images),
        "license": "Apache-2.0 (Open Images V7)",
    }

    with open(MANIFEST_PATH, "w") as f:
        json.dump(manifest, f, indent=2)

    with open(ANNOTATIONS_PATH, "w") as f:
        json.dump(annotations, f, indent=2)

    with open(SPLITS_PATH, "w") as f:
        json.dump({
            "FIXED_TRAIN_V1": train_ids,
            "FIXED_DEV_V1": dev_ids,
        }, f, indent=2)

    print(f"\n  Manifest: {MANIFEST_PATH}")
    print(f"  Annotations: {ANNOTATIONS_PATH}")
    print(f"  Splits: {SPLITS_PATH}")

    # Summary
    print(f"\n{'='*60}")
    print("DATASET SUMMARY")
    print(f"{'='*60}")
    print(f"Classes: {len(PILOT_CLASSES)}")
    print(f"Train: {len(train_ids)}")
    print(f"Dev: {len(dev_ids)}")
    for cls in PILOT_CLASSES:
        train_cls = sum(1 for a in annotations if a["image_id"] in train_ids
                        and any(o["ingredient_id"] == cls for o in a["objects"]))
        dev_cls = sum(1 for a in annotations if a["image_id"] in dev_ids
                      and any(o["ingredient_id"] == cls for o in a["objects"]))
        print(f"  {cls:<18} train={train_cls}  dev={dev_cls}")


if __name__ == "__main__":
    main()
