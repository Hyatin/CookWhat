#!/usr/bin/env python3
"""Generate deterministic 16-image tiny split for overfit testing.

Selection rule: first 16 images from COCO train JSON sorted by image_id.
This guarantees:
  - image filenames exactly match COCO image records
  - annotations are filtered by the same image_ids
  - YOLOX and NanoDet use identical images

Usage:
    python generate_tiny_split.py --coco-json /path/to/instances_train.json --images-dir /path/to/images/train --out-dir /path/to/tiny
"""

import argparse
import json
import shutil
from pathlib import Path


def generate_tiny_split(coco_json: Path, images_dir: Path, out_dir: Path, n: int = 16) -> dict:
    """Generate deterministic tiny split.

    Returns metadata dict with selected image IDs and verification info.
    """
    with open(coco_json) as f:
        coco = json.load(f)

    # Sort by image_id for determinism
    sorted_images = sorted(coco["images"], key=lambda img: img["id"])
    selected_images = sorted_images[:n]
    selected_ids = {img["id"] for img in selected_images}

    # Filter annotations to selected images
    selected_annotations = [
        ann for ann in coco["annotations"]
        if ann["image_id"] in selected_ids
    ]

    # Create output COCO JSON
    tiny_coco = {
        "info": coco.get("info", {}),
        "licenses": coco.get("licenses", []),
        "categories": coco["categories"],
        "images": selected_images,
        "annotations": selected_annotations,
    }

    # Write COCO JSON
    out_dir.mkdir(parents=True, exist_ok=True)
    ann_dir = out_dir / "annotations"
    ann_dir.mkdir(exist_ok=True)
    ann_path = ann_dir / "instances_train.json"
    with open(ann_path, "w") as f:
        json.dump(tiny_coco, f, indent=2)

    # Copy images
    img_out_dir = out_dir / "images" / "train"
    img_out_dir.mkdir(parents=True, exist_ok=True)

    copied = []
    missing = []
    for img in selected_images:
        fname = img["file_name"]
        src = images_dir / fname
        dst = img_out_dir / fname
        if src.exists():
            shutil.copy2(src, dst)
            copied.append(fname)
        else:
            missing.append(fname)

    # Generate verification metadata
    metadata = {
        "selection_rule": "first N images sorted by image_id",
        "n": n,
        "selected_image_ids": sorted(selected_ids),
        "selected_filenames": [img["file_name"] for img in selected_images],
        "total_annotations": len(selected_annotations),
        "images_copied": len(copied),
        "images_missing": len(missing),
        "missing_filenames": missing,
    }

    # Write metadata for verification
    meta_path = out_dir / "tiny_split_meta.json"
    with open(meta_path, "w") as f:
        json.dump(metadata, f, indent=2)

    return metadata


def main():
    parser = argparse.ArgumentParser(description="Generate deterministic tiny split")
    parser.add_argument("--coco-json", required=True, help="Path to instances_train.json")
    parser.add_argument("--images-dir", required=True, help="Path to images/train/")
    parser.add_argument("--out-dir", required=True, help="Output directory for tiny split")
    parser.add_argument("--n", type=int, default=16, help="Number of images (default: 16)")
    args = parser.parse_args()

    metadata = generate_tiny_split(
        coco_json=Path(args.coco_json),
        images_dir=Path(args.images_dir),
        out_dir=Path(args.out_dir),
        n=args.n,
    )

    print(f"Tiny split generated:")
    print(f"  Images: {metadata['images_copied']}/{metadata['n']}")
    print(f"  Annotations: {metadata['total_annotations']}")
    print(f"  Missing: {metadata['images_missing']}")
    print(f"  Output: {args.out_dir}")
    if metadata["missing_filenames"]:
        print(f"  WARNING: Missing files: {metadata['missing_filenames']}")


if __name__ == "__main__":
    main()
