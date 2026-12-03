#!/usr/bin/env python3
"""Download Open Images via Flickr URLs from the image index CSV.

Uses the official Open Images image CSV which maps image IDs to Flickr URLs.
No MongoDB or FiftyOne backend required.
"""

import csv
import hashlib
import json
import shutil
import sys
import time
from pathlib import Path
from urllib.request import urlopen, Request

DATASET_DIR = Path("data/vision/fixed_detector")
IMAGES_DIR = DATASET_DIR / "images"
ANNOTATIONS_PATH = DATASET_DIR / "annotations.json"
SPLITS_PATH = DATASET_DIR / "splits.json"

# FiftyOne cached image CSV
TRAIN_CSV = Path.home() / "fiftyone/open-images-v7/train/metadata/image_ids.csv"
VAL_CSV = Path.home() / "fiftyone/open-images-v7/validation/metadata/image_ids.csv"

OI_USER_AGENT = "Mozilla/5.0 (compatible; CookWhat/1.0; research)"


def download_file(url: str, dest: Path, max_retries: int = 2) -> bool:
    """Download a file with retries."""
    for attempt in range(max_retries):
        try:
            req = Request(url, headers={"User-Agent": OI_USER_AGENT})
            with urlopen(req, timeout=15) as response:
                data = response.read()
                if len(data) < 1000:  # Too small, likely error page
                    return False
                dest.write_bytes(data)
                return True
        except Exception:
            if attempt < max_retries - 1:
                time.sleep(1)
    return False


def main():
    print("=== Download Open Images via Flickr URLs ===\n")

    # Load needed image IDs
    with open(ANNOTATIONS_PATH) as f:
        annotations = json.load(f)
    with open(SPLITS_PATH) as f:
        splits = json.load(f)

    all_image_ids = set(a["image_id"] for a in annotations)

    # Check existing
    existing = set()
    for img_id in all_image_ids:
        if (IMAGES_DIR / f"{img_id}.jpg").exists():
            existing.add(img_id)
    need = all_image_ids - existing
    print(f"Total needed: {len(all_image_ids)}, Already have: {len(existing)}, To download: {len(need)}\n")

    if not need:
        print("All images already downloaded!")
        return

    # Build URL index from CSV files
    url_index = {}  # image_id → original_url
    for csv_path, split_name in [(TRAIN_CSV, "train"), (VAL_CSV, "validation")]:
        if not csv_path.exists():
            print(f"  {split_name} CSV not found: {csv_path}")
            continue

        print(f"  Scanning {split_name} CSV for URLs...")
        with open(csv_path, "r") as f:
            reader = csv.DictReader(f)
            for row in reader:
                img_id = row.get("ImageID", "")
                if img_id in need:
                    url = row.get("OriginalURL", "")
                    if url:
                        url_index[img_id] = url

        print(f"    Found URLs for {len(set(url_index) & need)} needed images")

    print(f"\n  Total URLs found: {len(url_index)}")

    # Download
    IMAGES_DIR.mkdir(parents=True, exist_ok=True)
    downloaded = 0
    failed = 0
    failed_ids = []

    sorted_need = sorted(need)
    for idx, img_id in enumerate(sorted_need):
        if img_id not in url_index:
            failed += 1
            failed_ids.append(img_id)
            continue

        dest = IMAGES_DIR / f"{img_id}.jpg"
        url = url_index[img_id]

        if download_file(url, dest):
            downloaded += 1
        else:
            failed += 1
            failed_ids.append(img_id)

        if (idx + 1) % 50 == 0:
            print(f"  Progress: {idx + 1}/{len(sorted_need)} ({downloaded} ok, {failed} failed)")

    print(f"\n  Downloaded: {downloaded}")
    print(f"  Failed: {failed}")

    if failed_ids:
        print(f"  Failed IDs (first 10): {failed_ids[:10]}")

    # Final count
    final = sum(1 for img_id in all_image_ids if (IMAGES_DIR / f"{img_id}.jpg").exists())
    print(f"\n  Final: {final}/{len(all_image_ids)} images available")


if __name__ == "__main__":
    main()
