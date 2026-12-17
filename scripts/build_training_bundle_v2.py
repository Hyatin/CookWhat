#!/usr/bin/env python3
"""Build TRAINING_READY_V2 bundle with all execution blockers fixed.

Changes from V1:
- YOLOX installed from source (pinned revision)
- COCO JSON annotations (shared by both frameworks)
- Proper NanoDet config with all required fields
- --sanity and --tiny-overfit modes
- Pinned dependencies
- No hardcoded paths
"""

import hashlib
import json
import shutil
from pathlib import Path

# Paths
DATASET_DIR = Path("data/vision/fixed_detector")
BUNDLE_DIR = DATASET_DIR / "TRAINING_READY_V2"
SCRIPTS_DIR = Path("scripts")

# Class mapping (authoritative)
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


def copy_yolo_format(bundle_dir: Path):
    """Copy YOLO format dataset."""
    src = DATASET_DIR / "training" / "yolo_format"
    dst = bundle_dir / "yolo_format"

    if dst.exists():
        shutil.rmtree(dst)
    shutil.copytree(src, dst)

    # Count
    train_images = list((dst / "images" / "train").glob("*.jpg"))
    dev_images = list((dst / "images" / "dev").glob("*.jpg"))
    train_labels = list((dst / "labels" / "train").glob("*.txt"))
    dev_labels = list((dst / "labels" / "dev").glob("*.txt"))

    return {
        "train_images": len(train_images),
        "dev_images": len(dev_images),
        "train_labels": len(train_labels),
        "dev_labels": len(dev_labels),
    }


def generate_coco_annotations(bundle_dir: Path):
    """Generate COCO JSON annotations from YOLO format."""
    import sys
    sys.path.insert(0, str(SCRIPTS_DIR))
    from convert_yolo_to_coco import convert_split

    coco_dir = bundle_dir / "coco_format"
    annotations_dir = coco_dir / "annotations"
    annotations_dir.mkdir(parents=True, exist_ok=True)

    # Create symlinks for images (shared with YOLO format)
    yolo_dir = bundle_dir / "yolo_format"
    for split in ["train", "dev"]:
        src_images = yolo_dir / "images" / split
        dst_images = coco_dir / "images" / split
        if dst_images.exists():
            dst_images.unlink()
        dst_images.parent.mkdir(parents=True, exist_ok=True)
        dst_images.symlink_to(src_images.resolve())

    # Convert annotations
    results = {}
    for split in ["train", "dev"]:
        output_path = annotations_dir / f"instances_{split}.json"
        result = convert_split(yolo_dir, split, output_path)
        results[split] = result

    return results


def copy_scripts(bundle_dir: Path):
    """Copy training and utility scripts."""
    scripts = [
        "train_yolox_nano_v2.sh",
        "train_nanodet_plus_v2.sh",
        "eval_yolox_nano.sh",
        "eval_nanodet_plus.sh",
        "export_yolox_nano.sh",
        "export_nanodet_plus.sh",
        "setup_training_env.sh",
        "cookwhat_yolox_nano.py",
        "cookwhat_nanodet_plus.yml",
        "convert_yolo_to_coco.py",
        "requirements-yolox.txt",
        "requirements-nanodet.txt",
    ]

    copied = []
    for script in scripts:
        src = SCRIPTS_DIR / script
        if src.exists():
            dst = bundle_dir / "scripts" / script
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dst)
            dst.chmod(0o755 if script.endswith(".sh") else 0o644)
            copied.append(script)
        else:
            print(f"  WARNING: {script} not found")

    return copied


def create_dataset_yaml(bundle_dir: Path):
    """Create dataset.yaml for YOLOX."""
    yaml_content = """# CookWhat Dataset Config for YOLOX
# 8 classes: bell_pepper, broccoli, carrot, chicken, egg, mushroom, potato, tomato

names:
  0: bell_pepper
  1: broccoli
  2: carrot
  3: chicken
  4: egg
  5: mushroom
  6: potato
  7: tomato
nc: 8
path: .
train: images/train
val: images/dev
"""
    yaml_path = bundle_dir / "yolo_format" / "dataset.yaml"
    with open(yaml_path, "w") as f:
        f.write(yaml_content)

    return yaml_path


def create_readme(bundle_dir: Path, dataset_stats: dict):
    """Create comprehensive README."""
    readme = f"""# CookWhat 固定词汇检测器训练包 V2

**模型许可证**: Apache-2.0 (YOLOX-Nano, NanoDet-Plus)

---

## A. 包内容

```
TRAINING_READY_V2/
├── README.md                    # 本文件
├── scripts/
│   ├── setup_training_env.sh    # 环境安装脚本
│   ├── train_yolox_nano_v2.sh   # YOLOX 训练脚本 (sanity/tiny-overfit/full)
│   ├── train_nanodet_plus_v2.sh # NanoDet 训练脚本 (sanity/tiny-overfit/full)
│   ├── eval_yolox_nano.sh       # YOLOX 评估脚本
│   ├── eval_nanodet_plus.sh     # NanoDet 评估脚本
│   ├── export_yolox_nano.sh     # YOLOX ONNX 导出脚本
│   ├── export_nanodet_plus.sh   # NanoDet ONNX 导出脚本
│   ├── cookwhat_yolox_nano.py   # YOLOX 自定义 Exp 文件
│   ├── cookwhat_nanodet_plus.yml # NanoDet 完整配置文件
│   ├── convert_yolo_to_coco.py  # YOLO → COCO 格式转换
│   ├── requirements-yolox.txt   # YOLOX 依赖
│   └── requirements-nanodet.txt # NanoDet 依赖
├── yolo_format/
│   ├── dataset.yaml
│   ├── images/
│   │   ├── train/ ({dataset_stats['yolo']['train_images']} images)
│   │   └── dev/ ({dataset_stats['yolo']['dev_images']} images)
│   └── labels/
│       ├── train/ ({dataset_stats['yolo']['train_labels']} labels)
│       └── dev/ ({dataset_stats['yolo']['dev_labels']} labels)
├── coco_format/
│   ├── images/ → yolo_format/images (symlink)
│   └── annotations/
│       ├── instances_train.json
│       └── instances_dev.json
└── weights/                     # 下载的预训练权重 (运行setup后)
```

## B. 数据集说明

- **获取池**: 254 images (从 Open Images V7 下载)
- **最终训练集**: {dataset_stats['yolo']['train_images']} images
- **最终验证集**: {dataset_stats['yolo']['dev_images']} images
- **排除**: {254 - dataset_stats['yolo']['train_images'] - dataset_stats['yolo']['dev_images']} images (depiction filtering + split adjustment)
- **类别数**: 8
- **注释格式**: YOLO TXT + COCO JSON (两者等价)

## C. 推荐环境

- **OS**: Ubuntu 24.04 (WSL2 或原生)
- **Python**: 3.8-3.10 (推荐 3.9)
- **GPU**: NVIDIA RTX 3070 Ti (8GB VRAM)
- **CUDA**: 11.8+

## D. 安装步骤

### 1. 运行安装脚本

```bash
cd TRAINING_READY_V2
bash scripts/setup_training_env.sh
```

该脚本会自动:
- 安装 PyTorch 2.0.1+cu118
- 从 source 安装 YOLOX (v0.3.0): `git clone https://github.com/Megvii-BaseDetection/YOLOX.git`
- 从 source 安装 NanoDet (v1.0.0-alpha-1): `git clone https://github.com/RangiLyu/nanodet.git`

### 2. 验证 GPU

```bash
python3 -c "
import torch
assert torch.cuda.is_available(), 'CUDA not available'
print(f'GPU: {{torch.cuda.get_device_name(0)}}')
print(f'VRAM: {{torch.cuda.get_device_properties(0).total_mem / 1024**3:.1f}} GB')
"
```

## E. YOLOX-Nano 训练流程

### Sanity 检查

```bash
bash scripts/train_yolox_nano_v2.sh --sanity
```

验证: 环境、数据集、模型、前向/反向传播

### Tiny Overfit 测试

```bash
bash scripts/train_yolox_nano_v2.sh --tiny-overfit
```

验证: loss 下降 (16 images, 5 epochs)

### 完整训练

```bash
bash scripts/train_yolox_nano_v2.sh
```

训练 300 epochs，输出: `yolox_workspace/YOLOX_outputs/cookwhat_yolox_nano/best_ckpt.pth`

### 评估

```bash
bash scripts/eval_yolox_nano.sh
```

### 导出 ONNX

```bash
bash scripts/export_yolox_nano.sh
```

输出: `yolox_workspace/weights/yolox_nano_cookwhat.onnx`

## F. NanoDet-Plus 训练流程

### Sanity 检查

```bash
bash scripts/train_nanodet_plus_v2.sh --sanity
```

### Tiny Overfit 测试

```bash
bash scripts/train_nanodet_plus_v2.sh --tiny-overfit
```

### 完整训练

```bash
bash scripts/train_nanodet_plus_v2.sh
```

训练 300 epochs，输出: `nanodet_workspace/workspace/cookwhat_nanodet_plus/model_best/model_best.pth`

### 评估

```bash
bash scripts/eval_nanodet_plus.sh
```

### 导出 ONNX

```bash
bash scripts/export_nanodet_plus.sh
```

输出: `nanodet_workspace/weights/nanodet_plus_cookwhat.onnx`

## G. 类别映射 (唯一权威)

```
0: bell_pepper    # 甜椒
1: broccoli       # 西兰花
2: carrot         # 胡萝卜
3: chicken        # 鸡肉
4: egg            # 鸡蛋
5: mushroom       # 蘑菇
6: potato         # 土豆
7: tomato         # 番茄
```

## H. 固定版本

| 组件 | 版本/修订 |
|------|----------|
| Python | 3.8-3.10 |
| PyTorch | 2.0.1+cu118 |
| torchvision | 0.15.2+cu118 |
| YOLOX | v0.3.0 (source) |
| NanoDet | v1.0.0-alpha-1 (source) |

## I. 需要带回 Pi 的文件

训练完成后，复制以下文件回 Raspberry Pi:

```bash
# YOLOX
scp yolox_workspace/YOLOX_outputs/cookwhat_yolox_nano/best_ckpt.pth pi@raspberrypi:~/CookWhat/data/vision/fixed_detector/training/weights/
scp yolox_workspace/weights/yolox_nano_cookwhat.onnx pi@raspberrypi:~/CookWhat/data/vision/fixed_detector/training/weights/
scp yolox_workspace/weights/checksums_yolox.sha256 pi@raspberrypi:~/CookWhat/data/vision/fixed_detector/training/weights/

# NanoDet
scp nanodet_workspace/workspace/cookwhat_nanodet_plus/model_best/model_best.pth pi@raspberrypi:~/CookWhat/data/vision/fixed_detector/training/weights/
scp nanodet_workspace/weights/nanodet_plus_cookwhat.onnx pi@raspberrypi:~/CookWhat/data/vision/fixed_detector/training/weights/
scp nanodet_workspace/weights/checksums_nanodet.sha256 pi@raspberrypi:~/CookWhat/data/vision/fixed_detector/training/weights/
```

## J. Pi Benchmark

```bash
# 在 Raspberry Pi 上
pip install onnxruntime
python scripts/benchmark_fixed_detector.py
```

## K. 性能目标

- **mAP@0.5**: >50%
- **Recall**: >60% (多数类别)
- **Precision**: >80%
- **推理延迟**: <1秒 (Pi 5)

---

**生成时间**: 2026-08-19
**Bundle 版本**: V2
"""

    readme_path = bundle_dir / "README.md"
    with open(readme_path, "w") as f:
        f.write(readme)

    return readme_path


def main():
    print("=== Build TRAINING_READY_V2 Bundle ===\n")

    # Clean and create bundle directory
    if BUNDLE_DIR.exists():
        print(f"  Removing existing {BUNDLE_DIR}")
        shutil.rmtree(BUNDLE_DIR)

    print(f"  Creating {BUNDLE_DIR}")
    BUNDLE_DIR.mkdir(parents=True)

    # Step 1: Copy YOLO format
    print("\n[1/5] Copying YOLO format dataset...")
    yolo_stats = copy_yolo_format(BUNDLE_DIR)
    print(f"  Train: {yolo_stats['train_images']} images, {yolo_stats['train_labels']} labels")
    print(f"  Dev: {yolo_stats['dev_images']} images, {yolo_stats['dev_labels']} labels")

    # Step 2: Generate COCO annotations
    print("\n[2/5] Generating COCO JSON annotations...")
    coco_stats = generate_coco_annotations(BUNDLE_DIR)
    for split, stats in coco_stats.items():
        if stats:
            print(f"  {split}: {stats['images']} images, {stats['annotations']} annotations")

    # Step 3: Create dataset.yaml
    print("\n[3/5] Creating dataset.yaml...")
    yaml_path = create_dataset_yaml(BUNDLE_DIR)
    print(f"  Written: {yaml_path}")

    # Step 4: Copy scripts
    print("\n[4/5] Copying scripts...")
    copied = copy_scripts(BUNDLE_DIR)
    print(f"  Copied {len(copied)} scripts")

    # Step 5: Create README
    print("\n[5/5] Creating README...")
    dataset_stats = {
        "yolo": yolo_stats,
        "coco": coco_stats,
    }
    readme_path = create_readme(BUNDLE_DIR, dataset_stats)
    print(f"  Written: {readme_path}")

    # Summary
    print("\n" + "=" * 60)
    print("BUNDLE BUILD COMPLETE")
    print("=" * 60)
    print(f"\nBundle: {BUNDLE_DIR}")
    print(f"YOLO format: {yolo_stats['train_images']} train, {yolo_stats['dev_images']} dev")
    print(f"COCO format: annotations generated")
    print(f"Scripts: {len(copied)} files")
    print(f"\nNext: Copy {BUNDLE_DIR} to GPU machine")
    print(f"Then: bash scripts/setup_training_env.sh")


if __name__ == "__main__":
    main()
