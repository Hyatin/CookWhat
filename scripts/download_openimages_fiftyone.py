#!/usr/bin/env python3
"""Download Open Images dataset using FiftyOne.

FiftyOne handles the GCS access pattern correctly for Open Images.
"""

import json
import sys
from pathlib import Path

DATASET_DIR = Path("data/vision/fixed_detector")
ANNOTATIONS_PATH = DATASET_DIR / "annotations.json"
SPLITS_PATH = DATASET_DIR / "splits.json"
IMAGES_DIR = DATASET_DIR / "images"

# FiftyOne dataset name
FO_DATASET_NAME = "cookwhat-pilot-v1"


def main():
    import fiftyone as fo
    import fiftyone.zoo as foz

    print("=== Download Open Images via FiftyOne ===\n")

    # Load our annotations to get the image IDs we need
    with open(ANNOTATIONS_PATH) as f:
        annotations = json.load(f)
    with open(SPLITS_PATH) as f:
        splits = json.load(f)

    all_image_ids = set(a["image_id"] for a in annotations)
    train_ids = set(splits.get("FIXED_TRAIN_V1", []))
    dev_ids = set(splits.get("FIXED_DEV_V1", []))

    # Get the class MIDs we need
    oi_class_mids = {
        "Egg (Food)": "/m/033cnk",
        "Mushroom": "/m/052sf",
        "Tomato": "/m/07j87",
        "Potato": "/m/05vtc",
        "Carrot": "/m/0fj52s",
        "Broccoli": "/m/0hkxq",
        "Bell pepper": "/m/0jg57",
        "Chicken": "/m/09b5t",
    }
    target_mids = list(oi_class_mids.values())

    print(f"Need {len(all_image_ids)} images")
    print(f"Classes: {list(oi_class_mids.keys())}\n")

    # Check how many we already have
    existing = set()
    for img_id in all_image_ids:
        if (IMAGES_DIR / f"{img_id}.jpg").exists():
            existing.add(img_id)
    print(f"Already have: {len(existing)}")
    need = all_image_ids - existing
    print(f"Need to download: {len(need)}\n")

    if not need:
        print("All images already downloaded!")
        return

    # Use FiftyOne to download Open Images
    # We'll download a subset matching our class labels
    print("Downloading via FiftyOne (this may take a while)...")

    # Map our classes to FiftyOne Open Images label names
    fo_classes = list(oi_class_mids.keys())

    try:
        # Load Open Images V7 train split with our target classes
        dataset = foz.load_zoo_dataset(
            "open-images-v7",
            split="train",
            label_types=["detections"],
            classes=fo_classes,
            max_samples=len(need) + 100,  # Extra buffer
            dataset_name=FO_DATASET_NAME,
        )
        print(f"\nFiftyOne dataset loaded: {len(dataset)} samples")

        # Copy images to our directory
        copied = 0
        for sample in dataset:
            # Extract image ID from filepath
            filepath = sample.filepath
            img_id = Path(filepath).stem

            if img_id in need:
                dest = IMAGES_DIR / f"{img_id}.jpg"
                if not dest.exists():
                    import shutil
                    shutil.copy2(filepath, dest)
                    copied += 1

            if copied >= len(need):
                break

        print(f"\nCopied {copied} images to {IMAGES_DIR}")

        # Also try validation split
        dataset_val = foz.load_zoo_dataset(
            "open-images-v7",
            split="validation",
            label_types=["detections"],
            classes=fo_classes,
            max_samples=200,
            dataset_name=f"{FO_DATASET_NAME}-val",
        )

        copied_val = 0
        for sample in dataset_val:
            filepath = sample.filepath
            img_id = Path(filepath).stem
            if img_id in need:
                dest = IMAGES_DIR / f"{img_id}.jpg"
                if not dest.exists():
                    import shutil
                    shutil.copy2(filepath, dest)
                    copied_val += 1

        print(f"Copied {copied_val} validation images")

    except Exception as e:
        print(f"FiftyOne download failed: {e}")
        print("\nAlternative: use FiftyOne CLI to download manually:")
        print(f"  fiftyone zoo datasets load open-images-v7 --split train --classes {','.join(fo_classes[:3])} ...")
        return

    # Final count
    final_existing = sum(1 for img_id in all_image_ids if (IMAGES_DIR / f"{img_id}.jpg").exists())
    print(f"\nFinal: {final_existing}/{len(all_image_ids)} images available")


if __name__ == "__main__":
    main()
