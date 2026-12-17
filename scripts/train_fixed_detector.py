#!/usr/bin/env python3
"""Training pipeline for fixed-vocabulary detector.

Supports YOLOX-Nano and NanoDet-Plus with YOLO format annotations.
Generates TRAINING_READY bundle if no GPU available.
"""

import json
import shutil
import sys
from pathlib import Path

DATASET_DIR = Path("data/vision/fixed_detector")
IMAGES_DIR = DATASET_DIR / "images"
ANNOTATIONS_PATH = DATASET_DIR / "annotations.json"
SPLITS_PATH = DATASET_DIR / "splits.json"
MANIFEST_PATH = DATASET_DIR / "manifest.json"

# Training output
TRAINING_DIR = DATASET_DIR / "training"
YOLO_DIR = TRAINING_DIR / "yolo_format"
WEIGHTS_DIR = TRAINING_DIR / "weights"

# Class mapping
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


def check_gpu():
    """Check if GPU is available."""
    try:
        import torch
        if torch.cuda.is_available():
            return True, torch.cuda.get_device_name(0)
        if hasattr(torch.backends, "mps") and torch.backends.mps.is_available():
            return True, "Apple Silicon MPS"
    except ImportError:
        pass
    return False, "CPU only"


def convert_to_yolo_format(annotations, split_name, split_ids):
    """Convert annotations to YOLO format.

    YOLO format: class_id x_center y_center width height (normalized)
    """
    label_dir = YOLO_DIR / "labels" / split_name
    label_dir.mkdir(parents=True, exist_ok=True)

    image_dir = YOLO_DIR / "images" / split_name
    image_dir.mkdir(parents=True, exist_ok=True)

    converted = 0
    skipped = 0

    for ann in annotations:
        img_id = ann["image_id"]
        if img_id not in split_ids:
            continue

        src_img = IMAGES_DIR / f"{img_id}.jpg"
        if not src_img.exists():
            skipped += 1
            continue

        # Copy image
        dst_img = image_dir / f"{img_id}.jpg"
        if not dst_img.exists():
            shutil.copy2(src_img, dst_img)

        # Convert bboxes
        yolo_lines = []
        for obj in ann["objects"]:
            cls_name = obj["ingredient_id"]
            if cls_name not in CLASSES:
                continue
            cls_id = CLASSES.index(cls_name)

            bbox = obj["bbox"]  # [x_min, y_min, x_max, y_max]
            x_min, y_min, x_max, y_max = bbox

            # Convert to YOLO format: x_center, y_center, width, height
            x_center = (x_min + x_max) / 2
            y_center = (y_min + y_max) / 2
            width = x_max - x_min
            height = y_max - y_min

            # Validate
            if not (0 <= x_center <= 1 and 0 <= y_center <= 1 and
                    0 < width <= 1 and 0 < height <= 1):
                continue

            yolo_lines.append(f"{cls_id} {x_center:.6f} {y_center:.6f} {width:.6f} {height:.6f}")

        # Write label file
        label_file = label_dir / f"{img_id}.txt"
        with open(label_file, "w") as f:
            f.write("\n".join(yolo_lines))

        converted += 1

    return converted, skipped


def create_yolo_config():
    """Create YOLO dataset config YAML."""
    config = {
        "path": ".",
        "train": "images/train",
        "val": "images/dev",
        "names": {i: cls for i, cls in enumerate(CLASSES)},
        "nc": len(CLASSES),
    }

    config_path = YOLO_DIR / "dataset.yaml"
    with open(config_path, "w") as f:
        import yaml
        yaml.dump(config, f, default_flow_style=False)

    return config_path


def create_training_script(model_type: str):
    """Create training script for the specified model."""

    if model_type == "yolox_nano":
        script = """#!/bin/bash
# YOLOX-Nano Training Script for CookWhat Fixed Detector
# Run this on a machine with GPU (CUDA)

set -e

# Install dependencies
pip install yolox torch torchvision

# Download YOLOX-Nano pretrained weights
mkdir -p weights
wget -P weights https://github.com/Megvii-BaseDetection/YOLOX/releases/download/0.1.1rc0/yolox_nano.pth

# Train
cd yolo_format
python -m yolox.tools.train \\
    -f exps/default/yolox_nano.py \\
    -d 1 \\
    -b 16 \\
    --fp16 \\
    -o \\
    -c ../weights/yolox_nano.pth \\
    --dataset .

# Export to ONNX
python -m yolox.tools.export_onnx \\
    -f exps/default/yolox_nano.py \\
    -c ../weights/best_ckpt.pth \\
    -o ../weights/yolox_nano.onnx \\
    --dataset .
"""
    elif model_type == "nanodet_plus":
        script = """#!/bin/bash
# NanoDet-Plus Training Script for CookWhat Fixed Detector
# Run this on a machine with GPU (CUDA)

set -e

# Install dependencies
pip install nanodet torch torchvision

# Download NanoDet-Plus pretrained weights
mkdir -p weights
wget -P weights https://github.com/RangiLyu/nanodet/releases/download/v1.0.0-alpha-1/nanodet-plus-m_320.pth

# Create config
cat > nanodet_config.yml << 'EOF'
save_dir: weights
model:
  arch:
    name: GFL
    backbone:
      name: ShuffleNetV2
      model_size: 1.0x
      out_stages: [2, 3, 4]
    fpn:
      name: PAN
      in_channels: [116, 232, 464]
      out_channels: 96
      start_level: 0
      num_outs: 3
    head:
      name: GFLHead
      num_classes: 8
      in_channels: 96
      stacked_convs: 2
      feat_channels: 96
      reg_max: 7
data:
  train:
    name: coco
    img_path: yolo_format/images/train
    ann_path: yolo_format/labels/train
    input_size: [320, 320]
    keep_ratio: True
  val:
    name: coco
    img_path: yolo_format/images/dev
    ann_path: yolo_format/labels/dev
    input_size: [320, 320]
    keep_ratio: True
device:
  gpu_ids: [0]
  batchsize: 16
  workers_per_gpu: 4
EOF

# Train
nanodet train --config nanodet_config.yml --seed 0

# Export to ONNX
nanodet export --config nanodet_config.yml --model weights/model_best/model_best.pth --output weights/nanodet_plus.onnx
"""
    else:
        raise ValueError(f"Unknown model type: {model_type}")

    script_path = TRAINING_DIR / f"train_{model_type}.sh"
    with open(script_path, "w") as f:
        f.write(script)
    script_path.chmod(0o755)

    return script_path


def create_training_ready_bundle():
    """Create TRAINING_READY bundle for external GPU execution."""

    bundle_dir = DATASET_DIR / "TRAINING_READY"
    bundle_dir.mkdir(exist_ok=True)

    # Copy YOLO format dataset
    if YOLO_DIR.exists():
        shutil.copytree(YOLO_DIR, bundle_dir / "yolo_format", dirs_exist_ok=True)

    # Copy training scripts
    for script in TRAINING_DIR.glob("train_*.sh"):
        shutil.copy2(script, bundle_dir / script.name)

    # Create README
    readme = f"""# CookWhat Fixed Detector - TRAINING_READY Bundle

## Overview
This bundle contains everything needed to train the CookWhat fixed-vocabulary
ingredient detector on a GPU machine.

## Dataset
- Classes: {len(CLASSES)} ({', '.join(CLASSES)})
- Format: YOLO (class_id x_center y_center width height)
- Train images: {len(list((YOLO_DIR / 'images/train').glob('*.jpg'))) if (YOLO_DIR / 'images/train').exists() else 'N/A'}
- Dev images: {len(list((YOLO_DIR / 'images/dev').glob('*.jpg'))) if (YOLO_DIR / 'images/dev').exists() else 'N/A'}

## Training Options

### Option 1: YOLOX-Nano (Recommended)
- Model: YOLOX-Nano (0.91M params)
- License: Apache-2.0
- Target: Pi 5 with ONNX Runtime
- Run: `bash train_yolox_nano.sh`

### Option 2: NanoDet-Plus
- Model: NanoDet-Plus (1.17M params)
- License: Apache-2.0
- Target: Pi 5 with ncnn
- Run: `bash train_nanodet_plus.sh`

## After Training
1. Copy trained weights back to this machine
2. Place in `data/vision/fixed_detector/training/weights/`
3. Run evaluation: `python scripts/evaluate_fixed_detector.py`

## Hardware Requirements
- GPU: Any CUDA-capable GPU (4GB+ VRAM recommended)
- RAM: 8GB+
- Storage: 2GB+
- Python: 3.8+
- PyTorch: 1.8+
"""

    with open(bundle_dir / "README.md", "w") as f:
        f.write(readme)

    return bundle_dir


def main():
    print("=== Fixed Detector Training Pipeline ===\n")

    # Check GPU
    has_gpu, gpu_name = check_gpu()
    print(f"GPU: {gpu_name}")
    print(f"Has GPU: {has_gpu}\n")

    # Load data
    with open(ANNOTATIONS_PATH) as f:
        annotations = json.load(f)
    with open(SPLITS_PATH) as f:
        splits = json.load(f)

    train_ids = set(splits["FIXED_TRAIN_V1"])
    dev_ids = set(splits["FIXED_DEV_V1"])

    # Check downloaded images
    downloaded = set(p.stem for p in IMAGES_DIR.glob("*.jpg"))
    train_available = train_ids & downloaded
    dev_available = dev_ids & downloaded

    print(f"Train images: {len(train_available)}/{len(train_ids)}")
    print(f"Dev images: {len(dev_available)}/{len(dev_ids)}\n")

    if len(train_available) < 50:
        print("ERROR: Not enough training images (< 50)")
        print("Run download_openimages_parallel.py first")
        sys.exit(1)

    # Convert to YOLO format
    print("Converting to YOLO format...")
    train_converted, train_skipped = convert_to_yolo_format(annotations, "train", train_available)
    dev_converted, dev_skipped = convert_to_yolo_format(annotations, "dev", dev_available)
    print(f"  Train: {train_converted} converted, {train_skipped} skipped")
    print(f"  Dev: {dev_converted} converted, {dev_skipped} skipped\n")

    # Create YOLO config
    print("Creating YOLO dataset config...")
    config_path = create_yolo_config()
    print(f"  Config: {config_path}\n")

    # Create training scripts
    print("Creating training scripts...")
    for model in ["yolox_nano", "nanodet_plus"]:
        script_path = create_training_script(model)
        print(f"  {model}: {script_path}")

    # Create TRAINING_READY bundle
    print("\nCreating TRAINING_READY bundle...")
    bundle_dir = create_training_ready_bundle()
    print(f"  Bundle: {bundle_dir}\n")

    # Summary
    print("=" * 60)
    print("TRAINING PIPELINE SUMMARY")
    print("=" * 60)
    print(f"Classes: {len(CLASSES)}")
    print(f"Train: {train_converted} images")
    print(f"Dev: {dev_converted} images")
    print(f"GPU: {'Available' if has_gpu else 'Not available'}")
    print()

    if has_gpu:
        print("GPU detected! You can train locally:")
        print(f"  bash {TRAINING_DIR}/train_yolox_nano.sh")
        print(f"  bash {TRAINING_DIR}/train_nanodet_plus.sh")
    else:
        print("No GPU detected. TRAINING_READY bundle created.")
        print(f"  {bundle_dir}")
        print()
        print("Transfer this bundle to a GPU machine and run training there.")
        print("See README.md in the bundle for instructions.")


if __name__ == "__main__":
    main()
