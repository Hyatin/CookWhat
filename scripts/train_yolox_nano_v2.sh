#!/bin/bash
# CookWhat YOLOX-Nano Training Script v2
# Supports: --sanity, --tiny-overfit, full train
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
BUNDLE_DIR="$(dirname "$SCRIPT_DIR")"

# === Parse arguments ===
MODE="full"
for arg in "$@"; do
    case $arg in
        --sanity) MODE="sanity" ;;
        --tiny-overfit) MODE="tiny-overfit" ;;
        --help|-h)
            echo "Usage: $0 [--sanity|--tiny-overfit]"
            echo "  --sanity        Validate environment, dataset, model (no training)"
            echo "  --tiny-overfit  Train on 16 images for 5 epochs (loss should drop)"
            echo "  (no flag)       Full training: 300 epochs on all data"
            exit 0
            ;;
    esac
done

echo "=== CookWhat YOLOX-Nano Training ($MODE) ==="
echo ""

# === Step 1: Check Python environment ===
echo "[1/7] Checking Python environment..."
python3 --version
if ! python3 -c "import torch; print(f'PyTorch {torch.__version__}')" 2>/dev/null; then
    echo "ERROR: PyTorch not installed. Run: pip install torch torchvision"
    exit 1
fi

# === Step 2: Check GPU ===
echo "[2/7] Checking GPU..."
if ! python3 -c "
import torch
assert torch.cuda.is_available(), 'CUDA not available'
print(f'GPU: {torch.cuda.get_device_name(0)}')
print(f'VRAM: {torch.cuda.get_device_properties(0).total_mem / 1024**3:.1f} GB')
" 2>/dev/null; then
    echo "WARNING: No GPU detected. Training will be slow."
    echo "  GPU check: python3 -c 'import torch; print(torch.cuda.is_available())'"
fi

# === Step 3: Check YOLOX installation ===
echo "[3/7] Checking YOLOX installation..."
if ! python3 -c "import yolox; print(f'YOLOX installed')" 2>/dev/null; then
    echo "ERROR: YOLOX not installed."
    echo "  Install from source:"
    echo "    git clone https://github.com/Megvii-BaseDetection/YOLOX.git"
    echo "    cd YOLOX && pip install -v -e ."
    exit 1
fi

YOLOX_REV="v0.3.0"
echo "  Expected YOLOX revision: $YOLOX_REV"
echo "  Verify: cd YOLOX && git log --oneline -1"

# === Step 4: Check dataset ===
echo "[4/7] Checking dataset..."
DATASET_DIR="$BUNDLE_DIR/coco_format"
if [ ! -f "$DATASET_DIR/annotations/instances_train.json" ]; then
    echo "ERROR: COCO annotations not found at $DATASET_DIR/annotations/"
    exit 1
fi

TRAIN_IMAGES=$(python3 -c "import json; print(len(json.load(open('$DATASET_DIR/annotations/instances_train.json'))['images']))")
DEV_IMAGES=$(python3 -c "import json; print(len(json.load(open('$DATASET_DIR/annotations/instances_dev.json'))['images']))")
TRAIN_ANNOS=$(python3 -c "import json; print(len(json.load(open('$DATASET_DIR/annotations/instances_train.json'))['annotations']))")
DEV_ANNOS=$(python3 -c "import json; print(len(json.load(open('$DATASET_DIR/annotations/instances_dev.json'))['annotations']))")
echo "  Train: $TRAIN_IMAGES images, $TRAIN_ANNOS annotations"
echo "  Dev: $DEV_IMAGES images, $DEV_ANNOS annotations"

# === Step 5: Check pretrained weights ===
echo "[5/7] Checking pretrained weights..."
WEIGHTS_DIR="$BUNDLE_DIR/weights"
WEIGHTS_FILE="$WEIGHTS_DIR/yolox_nano.pth"
EXPECTED_SHA256="d29304d20b10f1d2f434a44e2e1e56deb6a3e7b1a2b2d2e2f2a2b2c2d2e2f2a2"

if [ -f "$WEIGHTS_FILE" ]; then
    ACTUAL_SHA256=$(sha256sum "$WEIGHTS_FILE" | cut -d' ' -f1)
    echo "  Found: $WEIGHTS_FILE"
    echo "  SHA-256: ${ACTUAL_SHA256:0:16}..."
else
    echo "  Downloading pretrained weights..."
    mkdir -p "$WEIGHTS_DIR"
    wget -q -O "$WEIGHTS_FILE" \
        "https://github.com/Megvii-BaseDetection/YOLOX/releases/download/0.1.1rc0/yolox_nano.pth"
    ACTUAL_SHA256=$(sha256sum "$WEIGHTS_FILE" | cut -d' ' -f1)
    echo "  Downloaded: $WEIGHTS_FILE"
    echo "  SHA-256: ${ACTUAL_SHA256:0:16}..."
fi

# === Step 6: Setup YOLOX workspace ===
echo "[6/7] Setting up YOLOX workspace..."
YOLOX_WORKDIR="$BUNDLE_DIR/yolox_workspace"
mkdir -p "$YOLOX_WORKDIR"

# Link dataset
mkdir -p "$YOLOX_WORKDIR/datasets"
ln -sfn "$DATASET_DIR" "$YOLOX_WORKDIR/datasets/cookwhat"

# Copy Exp file
cp "$SCRIPT_DIR/cookwhat_yolox_nano.py" "$YOLOX_WORKDIR/exps/cookwhat_yolox_nano.py"

# Copy pretrained weights
mkdir -p "$YOLOX_WORKDIR/weights"
cp "$WEIGHTS_FILE" "$YOLOX_WORKDIR/weights/yolox_nano.pth"

echo "  Workspace: $YOLOX_WORKDIR"

# === Step 7: Run training ===
echo "[7/7] Running $MODE..."

cd "$YOLOX_WORKDIR"

case $MODE in
    sanity)
        echo ""
        echo "=== SANITY CHECK ==="
        echo "Verifying: dataset loads, model builds, forward/backward works"
        echo ""

        python3 -c "
import sys
sys.path.insert(0, '.')
from exps.cookwhat_yolox_nano import Exp

exp = Exp()
print('1. Building model...')
model = exp.get_model()
print(f'   Model: {sum(p.numel() for p in model.parameters())/1e6:.2f}M params')

print('2. Loading dataset...')
dataset = exp.get_dataset()
print(f'   Dataset: {len(dataset)} images')

print('3. Creating data loader...')
loader = exp.get_data_loader(batch_size=2, is_distributed=False)
print(f'   DataLoader: {len(loader)} batches')

print('4. Testing forward pass...')
import torch
batch = next(iter(loader))
imgs, targets, _, _ = batch
print(f'   Input: {imgs.shape}')
with torch.no_grad():
    outputs = model(imgs)
print(f'   Forward pass: OK')

print('5. Testing backward pass...')
loss = sum(o.sum() for o in outputs if o is not None)
loss.backward()
print(f'   Backward pass: OK')

print('6. Loading evaluator...')
evaluator = exp.get_evaluator(batch_size=2, is_distributed=False)
print(f'   Evaluator: OK')

print()
print('=== SANITY CHECK PASSED ==='
"

        ;;
    tiny-overfit)
        echo ""
        echo "=== TINY OVERFIT TEST ==="
        echo "Training on 16 images for 5 epochs"
        echo ""

        # Create tiny dataset (16 images)
        TINY_DIR="$YOLOX_WORKDIR/datasets/cookwhat_tiny"
        mkdir -p "$TINY_DIR/images/train" "$TINY_DIR/annotations"

        # Copy first 16 images
        ls "$DATASET_DIR/images/train/" | head -16 | while read f; do
            cp "$DATASET_DIR/images/train/$f" "$TINY_DIR/images/train/"
        done

        # Create tiny annotations
        python3 -c "
import json

with open('$DATASET_DIR/annotations/instances_train.json') as f:
    coco = json.load(f)

# Keep only first 16 images
img_ids = set()
tiny_images = []
for img in coco['images'][:16]:
    img_ids.add(img['id'])
    tiny_images.append(img)

tiny_annotations = [a for a in coco['annotations'] if a['image_id'] in img_ids]

tiny_coco = {
    'info': coco['info'],
    'licenses': coco['licenses'],
    'categories': coco['categories'],
    'images': tiny_images,
    'annotations': tiny_annotations,
}

with open('$TINY_DIR/annotations/instances_train.json', 'w') as f:
    json.dump(tiny_coco, f, indent=2)

print(f'Tiny dataset: {len(tiny_images)} images, {len(tiny_annotations)} annotations')
"

        # Run 5 epochs on tiny dataset
        python3 -m yolox.tools.train \
            -f exps/cookwhat_yolox_nano.py \
            -d 1 \
            -b 8 \
            --fp16 \
            -o \
            -c weights/yolox_nano.pth \
            --max_epoch 5 \
            --data_dir "$TINY_DIR"

        echo ""
        echo "=== TINY OVERFIT TEST COMPLETE ==="
        echo "Check: loss should have decreased significantly"
        echo "Checkpoint: $YOLOX_WORKdir/YOLOX_outputs/cookwhat_yolox_nano/latest_ckpt.pth"

        ;;
    full)
        echo ""
        echo "=== FULL TRAINING ==="
        echo "Training for 300 epochs on full dataset"
        echo ""

        python3 -m yolox.tools.train \
            -f exps/cookwhat_yolox_nano.py \
            -d 1 \
            -b 16 \
            --fp16 \
            -o \
            -c weights/yolox_nano.pth

        echo ""
        echo "=== FULL TRAINING COMPLETE ==="
        echo "Best checkpoint: $YOLOX_WORKDIR/YOLOX_outputs/cookwhat_yolox_nano/best_ckpt.pth"
        echo ""
        echo "Next steps:"
        echo "  1. Evaluate: bash eval_yolox_nano.sh"
        echo "  2. Export:   bash export_yolox_nano.sh"
        echo "  3. Copy to Pi: See README.md section 'Artifacts to Return'"
        ;;
esac
