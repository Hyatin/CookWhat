#!/usr/bin/env python3
"""Convert YOLO TXT annotations to COCO JSON format.

Deterministic conversion: same YOLO TXT → same COCO JSON.
"""

import json
import hashlib
from pathlib import Path
from datetime import datetime

CLASSES = [
    "bell_pepper",
    "broccoli",
    "carrot",
    "chicken",
    "egg",
    "mushroom",
    "potato",
    "tomato",
]


def yolo_to_coco_bbox(x_center, y_center, width, height, img_width, img_height):
    """Convert YOLO normalized bbox to COCO pixel bbox [x, y, w, h]."""
    x = (x_center - width / 2) * img_width
    y = (y_center - height / 2) * img_height
    w = width * img_width
    h = height * img_height
    return [round(x, 2), round(y, 2), round(w, 2), round(h, 2)]


def convert_split(yolo_dir: Path, split: str, output_path: Path):
    """Convert one split (train/dev) from YOLO to COCO JSON."""
    images_dir = yolo_dir / "images" / split
    labels_dir = yolo_dir / "labels" / split

    if not images_dir.exists() or not labels_dir.exists():
        print(f"  Skipping {split}: directories not found")
        return None

    # Collect all images
    image_files = sorted(images_dir.glob("*.jpg"))
    if not image_files:
        image_files = sorted(images_dir.glob("*.png"))

    coco = {
        "info": {
            "description": f"CookWhat Fixed Detector - {split}",
            "version": "1.0",
            "year": 2026,
            "date_created": datetime.utcnow().isoformat(),
        },
        "licenses": [{"id": 1, "name": "Open Images", "url": "https://opensource.google.com/openimages/"}],
        "categories": [],
        "images": [],
        "annotations": [],
    }

    # Add categories
    for i, cls in enumerate(CLASSES):
        coco["categories"].append({
            "id": i,
            "name": cls,
            "supercategory": "ingredient",
        })

    annotation_id = 0
    images_with_annotations = 0
    total_annotations = 0

    for img_idx, img_path in enumerate(sorted(image_files)):
        img_id = img_idx + 1  # COCO image IDs start at 1
        stem = img_path.stem

        # Try to get image dimensions from file
        # Default to 640x640 if we can't read (images are already normalized)
        img_width = 640
        img_height = 640

        # Try reading actual dimensions
        try:
            from PIL import Image
            with Image.open(img_path) as img:
                img_width, img_height = img.size
        except Exception:
            pass

        coco["images"].append({
            "id": img_id,
            "file_name": img_path.name,
            "width": img_width,
            "height": img_height,
        })

        # Read corresponding label file
        label_path = labels_dir / f"{stem}.txt"
        if not label_path.exists():
            continue

        has_annotations = False
        with open(label_path) as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                parts = line.split()
                if len(parts) != 5:
                    continue

                cls_id = int(parts[0])
                x_center = float(parts[1])
                y_center = float(parts[2])
                width = float(parts[3])
                height = float(parts[4])

                # Validate
                if cls_id < 0 or cls_id >= len(CLASSES):
                    continue
                if not (0 <= x_center <= 1 and 0 <= y_center <= 1):
                    continue
                if not (0 < width <= 1 and 0 < height <= 1):
                    continue

                # Convert to COCO bbox
                coco_bbox = yolo_to_coco_bbox(
                    x_center, y_center, width, height,
                    img_width, img_height
                )

                annotation_id += 1
                coco["annotations"].append({
                    "id": annotation_id,
                    "image_id": img_id,
                    "category_id": cls_id,
                    "bbox": coco_bbox,
                    "area": round(coco_bbox[2] * coco_bbox[3], 2),
                    "iscrowd": 0,
                })
                has_annotations = True
                total_annotations += 1

        if has_annotations:
            images_with_annotations += 1

    # Write JSON
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with open(output_path, "w") as f:
        json.dump(coco, f, indent=2)

    # Compute checksum
    checksum = hashlib.sha256(json.dumps(coco, sort_keys=True).encode()).hexdigest()[:16]

    print(f"  {split}: {len(coco['images'])} images, {total_annotations} annotations, checksum={checksum}")

    return {
        "images": len(coco["images"]),
        "annotations": total_annotations,
        "categories": len(CLASSES),
        "checksum": checksum,
    }


def main():
    import sys
    yolo_dir = Path(sys.argv[1]) if len(sys.argv) > 1 else Path("data/vision/fixed_detector/TRAINING_READY_V2/yolo_format")
    output_dir = Path(sys.argv[2]) if len(sys.argv) > 2 else Path("data/vision/fixed_detector/TRAINING_READY_V2/coco_format")

    print("=== YOLO → COCO Conversion ===\n")

    for split in ["train", "dev"]:
        output_path = output_dir / "annotations" / f"instances_{split}.json"
        result = convert_split(yolo_dir, split, output_path)
        if result:
            print(f"  Written: {output_path}\n")


if __name__ == "__main__":
    main()
