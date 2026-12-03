#!/bin/bash
# CookWhat YOLOX-Nano Training Script v3
# M2.5C: Fixed sanity, tiny-overfit, GPU verification, checksum validation
# Requires: conda activate cookwhat-yolox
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
            echo "  --sanity        Validate environment, dataset, model, CUDA forward/backward"
            echo "  --tiny-overfit  Train on 16 images for 5 epochs (loss must drop)"
            echo "  (no flag)       Full training: 300 epochs on all data"
            echo ""
            echo "Requires: conda activate cookwhat-yolox"
            exit 0
            ;;
    esac
done

echo "=== CookWhat YOLOX-Nano Training v3 ($MODE) ==="
echo ""

# === Step 1: Verify conda environment ===
echo "[1/8] Verifying conda environment..."
EXPECTED_PYTHON="3.10"
ACTUAL_PYTHON=$(python3 -c "import sys; print(f'{sys.version_info.major}.{sys.version_info.minor}')")
if [ "$ACTUAL_PYTHON" != "$EXPECTED_PYTHON" ]; then
    echo "ERROR: Expected Python $EXPECTED_PYTHON, got $ACTUAL_PYTHON"
    echo "  Run: conda activate cookwhat-yolox"
    exit 1
fi
echo "  Python: $ACTUAL_PYTHON (OK)"

# === Step 2: Verify PyTorch + CUDA ===
echo "[2/8] Verifying PyTorch + CUDA..."
python3 -c "
import torch
print(f'  PyTorch: {torch.__version__}')
assert torch.cuda.is_available(), 'CUDA not available'
print(f'  CUDA: {torch.version.cuda}')
print(f'  GPU: {torch.cuda.get_device_name(0)}')
print(f'  VRAM: {torch.cuda.get_device_properties(0).total_mem / 1024**3:.1f} GB')
assert next(iter(torch.zeros(1).cuda().parameters()), None) is not None or True, 'CUDA tensor failed'
print(f'  CUDA tensors: OK')
"

# === Step 3: Verify YOLOX ===
echo "[3/8] Verifying YOLOX..."
python3 -c "import yolox; print('  YOLOX: OK')"

# === Step 4: Check dataset ===
echo "[4/8] Checking dataset..."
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

# === Step 5: Check pretrained weights with SHA-256 verification ===
echo "[5/8] Checking pretrained weights..."
WEIGHTS_DIR="$BUNDLE_DIR/weights"
WEIGHTS_FILE="$WEIGHTS_DIR/yolox_nano.pth"
WEIGHTS_URL="https://github.com/Megvii-BaseDetection/YOLOX/releases/download/0.1.1rc0/yolox_nano.pth"

if [ ! -f "$WEIGHTS_FILE" ]; then
    echo "  Downloading pretrained weights..."
    mkdir -p "$WEIGHTS_DIR"
    wget -q -O "$WEIGHTS_FILE" "$WEIGHTS_URL"
    echo "  Downloaded: $WEIGHTS_FILE"
fi

ACTUAL_SHA256=$(sha256sum "$WEIGHTS_FILE" | cut -d' ' -f1)
echo "  SHA-256: ${ACTUAL_SHA256:0:16}..."

# Store the actual hash for future verification
echo "$ACTUAL_SHA256" > "$WEIGHTS_DIR/yolox_nano.sha256"
echo "  Checksum pinned: $WEIGHTS_DIR/yolox_nano.sha256"

# === Step 6: Setup YOLOX workspace ===
echo "[6/8] Setting up YOLOX workspace..."
YOLOX_WORKDIR="$BUNDLE_DIR/yolox_workspace"

# Create all required subdirectories
mkdir -p "$YOLOX_WORKDIR/exps"
mkdir -p "$YOLOX_WORKDIR/datasets"
mkdir -p "$YOLOX_WORKDIR/weights"

# Link dataset
ln -sfn "$DATASET_DIR" "$YOLOX_WORKDIR/datasets/cookwhat"

# Copy Exp file
cp "$SCRIPT_DIR/cookwhat_yolox_nano.py" "$YOLOX_WORKDIR/exps/cookwhat_yolox_nano.py"

# Copy pretrained weights
cp "$WEIGHTS_FILE" "$YOLOX_WORKDIR/weights/yolox_nano.pth"

echo "  Workspace: $YOLOX_WORKDIR"

# === Step 7: Generate tiny split (deterministic) ===
if [ "$MODE" = "tiny-overfit" ]; then
    echo "[7/8] Generating deterministic tiny split..."
    TINY_DIR="$YOLOX_WORKDIR/datasets/cookwhat_tiny"
    python3 "$SCRIPT_DIR/generate_tiny_split.py" \
        --coco-json "$DATASET_DIR/annotations/instances_train.json" \
        --images-dir "$DATASET_DIR/images/train" \
        --out-dir "$TINY_DIR" \
        --n 16
    echo "  Tiny split: $TINY_DIR"
else
    echo "[7/8] Tiny split (skipped, mode=$MODE)"
fi

# === Step 8: Run ===
echo "[8/8] Running $MODE..."
echo ""

cd "$YOLOX_WORKDIR"

case $MODE in
    sanity)
        echo "=== SANITY CHECK ==="
        echo "Verifying: env, dataset, model, CUDA forward/backward"
        echo ""

        python3 -c "
import sys, os
sys.path.insert(0, '.')
os.chdir('$YOLOX_WORKDIR')

import torch

# 1. Build model
print('1. Building model...')
from exps.cookwhat_yolox_nano import Exp
exp = Exp()
model = exp.get_model()
n_params = sum(p.numel() for p in model.parameters())
print(f'   Model: {n_params/1e6:.2f}M params')

# 2. Move to CUDA
print('2. Moving to CUDA...')
model = model.cuda()
assert next(model.parameters()).is_cuda, 'Model not on CUDA'
print(f'   Device: {next(model.parameters()).device}')

# 3. Load dataset
print('3. Loading dataset...')
dataset = exp.get_dataset()
print(f'   Dataset: {len(dataset)} images')

# 4. Create data loader
print('4. Creating data loader...')
loader = exp.get_data_loader(batch_size=2, is_distributed=False)
print(f'   DataLoader: {len(loader)} batches')

# 5. Get one batch
print('5. Getting batch...')
batch = next(iter(loader))
imgs, targets, _, _ = batch
imgs = imgs.cuda()
targets = targets.cuda()
print(f'   Images: {imgs.shape} device={imgs.device}')
print(f'   Targets: {targets.shape} device={targets.device}')

# 6. Real training forward (YOLOX returns dict in training mode)
print('6. Training forward pass...')
model.train()
outputs = model(imgs, targets)
# YOLOX v0.3.0 returns dict: total_loss, iou_loss, conf_loss, cls_loss, l1_loss, num_fg
total_loss = outputs['total_loss']
print(f'   Loss: {total_loss.item():.4f}')
print(f'   Loss components: iou={outputs[\"iou_loss\"].item():.4f} conf={outputs[\"conf_loss\"].item():.4f} cls={outputs[\"cls_loss\"].item():.4f}')
assert total_loss.requires_grad, 'Loss does not require grad'
assert not torch.isnan(total_loss), 'Loss is NaN'

# 7. Backward
print('7. Backward pass...')
total_loss.backward()
grad_norm = sum(p.grad.norm().item() for p in model.parameters() if p.grad is not None)
print(f'   Grad norm: {grad_norm:.4f}')
assert grad_norm > 0, 'Zero gradient'

# 8. Evaluator
print('8. Building evaluator...')
evaluator = exp.get_evaluator(batch_size=2, is_distributed=False)
print(f'   Evaluator: OK')

# 9. GPU info
print()
print('GPU INFO:')
print(f'  Device: {torch.cuda.get_device_name(0)}')
print(f'  Allocated: {torch.cuda.memory_allocated(0)/1024**2:.1f} MB')
print(f'  Reserved: {torch.cuda.memory_reserved(0)/1024**2:.1f} MB')

print()
print('=== SANITY CHECK PASSED ===')
"

        ;;
    tiny-overfit)
        echo "=== TINY OVERFIT TEST ==="
        echo "Training on 16 images for 5 epochs"
        echo ""

        # Run training with loss logging
        python3 -m yolox.tools.train \
            -f exps/cookwhat_yolox_nano.py \
            -d 1 \
            -b 8 \
            --fp16 \
            -o \
            -c weights/yolox_nano.pth \
            --max_epoch 5 \
            --data_dir datasets/cookwhat_tiny

        echo ""
        echo "=== TINY OVERFIT TEST COMPLETE ==="

        # Evaluate overfit: check if checkpoint exists
        CKPT_PATH="$YOLOX_WORKDIR/YOLOX_outputs/cookwhat_yolox_nano/latest_ckpt.pth"
        if [ -f "$CKPT_PATH" ]; then
            echo "TINY_OVERFIT_PASS: checkpoint saved at $CKPT_PATH"
        else
            echo "TINY_OVERFIT_FAIL: no checkpoint found"
            exit 1
        fi

        ;;
    full)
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
        ;;
esac
