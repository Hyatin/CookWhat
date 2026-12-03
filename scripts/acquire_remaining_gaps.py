#!/usr/bin/env python3
"""Targeted acquisition for remaining H1/H2 gaps.

Efficient: only loads URLs for needed image IDs, not the full 1.7M CSV.
"""

import csv
import json
import time
from collections import defaultdict
from pathlib import Path
from urllib.request import urlopen, Request

V2_DIR = Path("data/vision/fixed_detector_v2")
CANDIDATES_DIR = V2_DIR / "candidates" / "positive"
CACHE_DIR = Path("data/vision/fixed_detector/cache")

TARGET_MIDS = {
    "/m/0jg57": "bell_pepper",
    "/m/0hkxq": "broccoli",
    "/m/0fj52s": "carrot",
    "/m/09b5t": "chicken",
    "/m/033cnk": "egg",
    "/m/052sf": "mushroom",
    "/m/05vtc": "potato",
    "/m/07j87": "tomato",
}

UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"


def main():
    # Load existing images
    existing = set()
    for f in CANDIDATES_DIR.glob("*.jpg"):
        existing.add(f.stem)
    v1_imgs = Path("data/vision/fixed_detector/images")
    for f in v1_imgs.glob("*.jpg"):
        existing.add(f.stem)
    print(f"Existing images: {len(existing)}")

    # Load quality report for gaps
    quality_path = V2_DIR / "quality" / "quality_report.json"
    quality = json.load(open(quality_path))
    per_class = quality.get("per_class_stats", {})

    # Compute remaining gaps
    gaps = {}
    for cls, stats in per_class.items():
        t_need = max(0, stats["target_train"] - stats["effective_train"])
        d_need = max(0, stats["target_dev"] - stats["effective_dev"])
        total = t_need + d_need
        if total > 0:
            gaps[cls] = total + 5  # buffer for group allocation
            print(f"  {cls}: train={stats['effective_train']}/{stats['target_train']} "
                  f"dev={stats['effective_dev']}/{stats['target_dev']} "
                  f"need={total} (acquiring {total + 5})")

    if not gaps:
        print("No gaps to fill!")
        return

    needed_classes = set(gaps.keys())

    # Scan bbox CSVs for candidates (only needed classes)
    print("\nScanning OI annotations...")
    class_candidates = defaultdict(list)
    for csv_name in ["train-annotations-bbox.csv", "validation-annotations-bbox.csv"]:
        p = CACHE_DIR / csv_name
        if not p.exists():
            continue
        with open(p) as f:
            reader = csv.DictReader(f)
            for row in reader:
                mid = row.get("LabelName", "")
                cls = TARGET_MIDS.get(mid)
                if cls not in needed_classes:
                    continue
                conf = int(row.get("Confidence", "0"))
                if conf != 1:
                    continue
                img_id = row.get("ImageID", "")
                if img_id in existing:
                    continue
                class_candidates[cls].append(img_id)

    # Select candidates per class (priority order)
    priority = ["potato", "chicken", "broccoli", "egg", "carrot", "mushroom"]
    download_queue = []
    for cls in priority:
        if cls not in gaps:
            continue
        gap = gaps[cls]
        cands = list(dict.fromkeys(class_candidates.get(cls, [])))
        download_queue.extend([(img_id, cls) for img_id in cands[:gap]])
        print(f"  {cls}: {len(cands)} available, queued {min(len(cands), gap)}")

    print(f"\nTotal download queue: {len(download_queue)}")

    # Load Flickr URLs only for needed IDs
    needed_ids = {img_id for img_id, _ in download_queue}
    print(f"Loading Flickr URLs for {len(needed_ids)} images...")

    flickr_urls = {}
    remaining = set(needed_ids)
    for split in ["train", "validation"]:
        if not remaining:
            break
        csv_path = Path.home() / f"fiftyone/open-images-v7/{split}/metadata/image_ids.csv"
        if not csv_path.exists():
            continue
        with open(csv_path) as f:
            reader = csv.DictReader(f)
            for row in reader:
                img_id = row.get("ImageID", "")
                if img_id in remaining:
                    url = row.get("OriginalURL", "")
                    if url:
                        flickr_urls[img_id] = url
                        remaining.discard(img_id)
                    if not remaining:
                        break
    print(f"Found {len(flickr_urls)} Flickr URLs")

    # Download
    print(f"\nDownloading...")
    downloaded = 0
    failed = 0
    per_class_counts = defaultdict(int)

    for img_id, cls in download_queue:
        url = flickr_urls.get(img_id)
        if not url:
            failed += 1
            continue

        dest = CANDIDATES_DIR / f"{img_id}.jpg"
        try:
            req = Request(url, headers={"User-Agent": UA, "Accept": "image/*,*/*;q=0.8"})
            with urlopen(req, timeout=15) as resp:
                data = resp.read()
                if len(data) < 1000:
                    failed += 1
                    continue
                dest.write_bytes(data)
                downloaded += 1
                per_class_counts[cls] += 1
                print(f"  + {img_id} ({cls}) {len(data):,}b")
        except Exception:
            failed += 1

        time.sleep(2.0)

    print(f"\nDownloaded: {downloaded}, Failed: {failed}")
    print(f"Per class: {dict(per_class_counts)}")

    # Save report
    report = {
        "downloaded": downloaded,
        "failed": failed,
        "per_class_counts": dict(per_class_counts),
    }
    with open(V2_DIR / "acquisition_report_2.json", "w") as f:
        json.dump(report, f, indent=2)


if __name__ == "__main__":
    main()
