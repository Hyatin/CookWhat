#!/usr/bin/env python3
"""Download Open Images via Flickr URLs using parallel requests."""

import csv
import json
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from urllib.request import urlopen, Request

DATASET_DIR = Path("data/vision/fixed_detector")
IMAGES_DIR = DATASET_DIR / "images"
ANNOTATIONS_PATH = DATASET_DIR / "annotations.json"
SPLITS_PATH = DATASET_DIR / "splits.json"

TRAIN_CSV = Path.home() / "fiftyone/open-images-v7/train/metadata/image_ids.csv"
VAL_CSV = Path.home() / "fiftyone/open-images-v7/validation/metadata/image_ids.csv"

OI_USER_AGENT = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"


def download_single(args):
    """Download a single image."""
    img_id, url, dest, delay = args
    time.sleep(delay)  # Rate limiting
    try:
        req = Request(url, headers={
            "User-Agent": OI_USER_AGENT,
            "Accept": "image/webp,image/apng,image/*,*/*;q=0.8",
            "Accept-Language": "en-US,en;q=0.9",
        })
        with urlopen(req, timeout=15) as response:
            data = response.read()
            if len(data) < 1000:
                return (img_id, False, "too small")
            dest.write_bytes(data)
            return (img_id, True, "ok")
    except Exception as e:
        return (img_id, False, str(e)[:50])


def main():
    print("=== Download Open Images (Parallel) ===\n")

    with open(ANNOTATIONS_PATH) as f:
        annotations = json.load(f)
    with open(SPLITS_PATH) as f:
        splits = json.load(f)

    all_image_ids = set(a["image_id"] for a in annotations)

    existing = set()
    for img_id in all_image_ids:
        if (IMAGES_DIR / f"{img_id}.jpg").exists():
            existing.add(img_id)
    need = all_image_ids - existing
    print(f"Total: {len(all_image_ids)}, Have: {len(existing)}, Need: {len(need)}\n")

    if not need:
        print("All images already downloaded!")
        return

    url_index = {}
    for csv_path in [TRAIN_CSV, VAL_CSV]:
        if not csv_path.exists():
            continue
        with open(csv_path) as f:
            reader = csv.DictReader(f)
            for row in reader:
                img_id = row.get("ImageID", "")
                if img_id in need:
                    url = row.get("OriginalURL", "")
                    if url:
                        url_index[img_id] = url

    print(f"URLs found: {len(url_index)}")

    IMAGES_DIR.mkdir(parents=True, exist_ok=True)

    tasks = []
    for i, img_id in enumerate(sorted(need)):
        if img_id in url_index:
            dest = IMAGES_DIR / f"{img_id}.jpg"
            delay = (i % 8) * 0.5  # Stagger requests
            tasks.append((img_id, url_index[img_id], dest, delay))

    print(f"Downloading {len(tasks)} images with 4 threads...\n")

    downloaded = 0
    failed = 0
    failed_reasons = {}

    with ThreadPoolExecutor(max_workers=4) as executor:
        futures = [executor.submit(download_single, task) for task in tasks]
        for future in as_completed(futures):
            img_id, success, reason = future.result()
            if success:
                downloaded += 1
            else:
                failed += 1
                failed_reasons[reason] = failed_reasons.get(reason, 0) + 1

            total_done = downloaded + failed
            if total_done % 50 == 0:
                print(f"  Progress: {total_done}/{len(tasks)} ({downloaded} ok, {failed} failed)")

    print(f"\nResults:")
    print(f"  Downloaded: {downloaded}")
    print(f"  Failed: {failed}")
    print(f"\nFailure reasons:")
    for reason, count in sorted(failed_reasons.items(), key=lambda x: -x[1]):
        print(f"  {count}x: {reason}")

    final = sum(1 for img_id in all_image_ids if (IMAGES_DIR / f"{img_id}.jpg").exists())
    print(f"\nFinal: {final}/{len(all_image_ids)} images available")


if __name__ == "__main__":
    main()
