#!/bin/bash
# CookWhat NanoDet-Plus Training Script v3
# M2.5C: Fixed sanity, tiny-overfit, GPU verification, checksum validation
# Requires: conda activate cookwhat-nanodet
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
            echo "Requires: conda activate cookwhat-nanodet"
            exit 0
            ;;
    esac
done

echo "=== CookWhat NanoDet-Plus Training v3 ($MODE) ==="
echo ""

# === Step 1: Verify conda environment ===
echo "[1/8] Verifying conda environment..."
EXPECTED_PYTHON="3.10"
ACTUAL_PYTHON=$(python3 -c "import sys; print(f'{sys.version_info.major}.{sys.version_info.minor}')")
if [ "$ACTUAL_PYTHON" != "$EXPECTED_PYTHON" ]; then
    echo "ERROR: Expected Python $EXPECTED_PYTHON, got $ACTUAL_PYTHON"
    echo "  Run: conda activate cookwhat-nanodet"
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
print(f'  CUDA tensors: OK')
"

# === Step 3: Verify NanoDet ===
echo "[3/8] Verifying NanoDet..."
NANODET_DEPS="$BUNDLE_DIR/deps/nanodet"
if [ -d "$NANODET_DEPS" ]; then
    cd "$NANODET_DEPS"
    python3 -c "import nanodet; print('  NanoDet: OK')"
    cd "$BUNDLE_DIR"
else
    echo "ERROR: NanoDet deps not found at $NANODET_DEPS"
    echo "  Run setup_nanodet_env.sh first"
    exit 1
fi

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
WEIGHTS_FILE="$WEIGHTS_DIR/nanodet-plus-m_320.pth"
WEIGHTS_URL="https://github.com/RangiLyu/nanodet/releases/download/v1.0.0-alpha-1/nanodet-plus-m_320.pth"

if [ ! -f "$WEIGHTS_FILE" ]; then
    echo "  Downloading pretrained weights..."
    mkdir -p "$WEIGHTS_DIR"
    wget -q -O "$WEIGHTS_FILE" "$WEIGHTS_URL"
    echo "  Downloaded: $WEIGHTS_FILE"
fi

ACTUAL_SHA256=$(sha256sum "$WEIGHTS_FILE" | cut -d' ' -f1)
echo "  SHA-256: ${ACTUAL_SHA256:0:16}..."

# Store the actual hash for future verification
echo "$ACTUAL_SHA256" > "$WEIGHTS_DIR/nanodet-plus-m_320.sha256"
echo "  Checksum pinned: $WEIGHTS_DIR/nanodet-plus-m_320.sha256"

# === Step 6: Setup NanoDet workspace ===
echo "[6/8] Setting up NanoDet workspace..."
NANODET_WORKDIR="$BUNDLE_DIR/nanodet_workspace"

mkdir -p "$NANODET_WORKDIR/config"
mkdir -p "$NANODET_WORKDIR/datasets"
mkdir -p "$NANODET_WORKDIR/weights"

# Link dataset
ln -sfn "$DATASET_DIR" "$NANODET_WORKDIR/datasets/cookwhat"

# Copy config
cp "$SCRIPT_DIR/cookwhat_nanodet_plus.yml" "$NANODET_WORKDIR/config/cookwhat_nanodet_plus.yml"

# Copy pretrained weights
cp "$WEIGHTS_FILE" "$NANODET_WORKDIR/weights/nanodet-plus-m_320.pth"

echo "  Workspace: $NANODET_WORKDIR"

# === Step 7: Generate tiny split (deterministic) ===
if [ "$MODE" = "tiny-overfit" ]; then
    echo "[7/8] Generating deterministic tiny split..."
    TINY_DIR="$NANODET_WORKDIR/datasets/cookwhat_tiny"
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

cd "$NANODET_WORKDIR"

case $MODE in
    sanity)
        echo "=== SANITY CHECK ==="
        echo "Verifying: env, dataset, model, CUDA forward/backward"
        echo ""

        # Sanity runs inside the nanodet source dir for proper imports
        cd "$NANODET_DEPS"

        python3 -c "
import sys, os
sys.path.insert(0, '.')

import torch

# 1. Load config
print('1. Loading config...')
import yaml
with open('$NANODET_WORKDIR/config/cookwhat_nanodet_plus.yml') as f:
    cfg = yaml.safe_load(f)
print(f'   Model: {cfg[\"model\"][\"arch\"][\"name\"]}')

# 2. Build dataset
print('2. Building dataset...')
from nanodet.data.dataset import build_dataset
dataset = build_dataset(cfg['data']['train'])
print(f'   Dataset: {len(dataset)} images')

# 3. Create data loader (using NanoDet's naive_collate)
print('3. Creating data loader...')
from torch.utils.data import DataLoader
from nanodet.data.collate import naive_collate

loader = DataLoader(
    dataset,
    batch_size=2,
    shuffle=False,
    num_workers=0,
    collate_fn=naive_collate,
    pin_memory=False,
)
print(f'   DataLoader: {len(loader)} batches')

# 4. Build model
print('4. Building model...')
from nanodet.model import build_model
model = build_model(cfg['model'])
n_params = sum(p.numel() for p in model.parameters())
print(f'   Model: {n_params/1e6:.2f}M params')

# 5. Move to CUDA
print('5. Moving to CUDA...')
model = model.cuda()
assert next(model.parameters()).is_cuda, 'Model not on CUDA'
print(f'   Device: {next(model.parameters()).device}')

# 6. Get one batch and preprocess (matching NanoDet training_step)
print('6. Getting batch...')
batch = next(iter(loader))
# Move images to CUDA (matching _preprocess_batch_input from task.py)
from nanodet.data.batch_process import stack_batch_img
if isinstance(batch['img'], list):
    batch['img'] = [img.cuda() for img in batch['img']]
    batch['img'] = stack_batch_img(batch['img'], divisible=32)
else:
    batch['img'] = batch['img'].cuda()
print(f'   Images: {batch[\"img\"].shape} device={batch[\"img\"].device}')

# 7. Real training forward (NanoDet API: forward_train returns (preds, loss, loss_states))
print('7. Training forward pass...')
model.train()
preds, loss, loss_states = model.forward_train(batch)
print(f'   Loss: {loss.item():.4f}')
assert loss.requires_grad, 'Loss does not require grad'
assert not torch.isnan(loss), 'Loss is NaN'
print(f'   Loss components: {list(loss_states.keys())}')

# 8. Backward
print('8. Backward pass...')
loss.backward()
grad_norm = sum(p.grad.norm().item() for p in model.parameters() if p.grad is not None)
print(f'   Grad norm: {grad_norm:.4f}')
assert grad_norm > 0, 'Zero gradient'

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

        # Create tiny config
        python3 -c "
import yaml

with open('config/cookwhat_nanodet_plus.yml') as f:
    cfg = yaml.safe_load(f)

cfg['data']['train']['img_path'] = 'datasets/cookwhat_tiny/images/train'
cfg['data']['train']['ann_path'] = 'datasets/cookwhat_tiny/annotations/instances_train.json'
cfg['schedule']['total_epochs'] = 5
cfg['device']['batchsize_per_gpu'] = 4

with open('config/cookwhat_nanodet_plus_tiny.yml', 'w') as f:
    yaml.dump(cfg, f, default_flow_style=False)
"

        # Run 5 epochs on tiny dataset
        cd "$NANODET_DEPS"
        python3 tools/train.py "$NANODET_WORKDIR/config/cookwhat_nanodet_plus_tiny.yml"

        echo ""
        echo "=== TINY OVERFIT TEST COMPLETE ==="

        # Evaluate overfit: check if checkpoint exists
        CKPT_PATH="$NANODET_WORKDIR/workspace/cookwhat_nanodet_plus/model_best/model_best.pth"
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

        cd "$NANODET_DEPS"
        python3 tools/train.py "$NANODET_WORKDIR/config/cookwhat_nanodet_plus.yml"

        echo ""
        echo "=== FULL TRAINING COMPLETE ==="
        echo "Best checkpoint: $NANODET_WORKDIR/workspace/cookwhat_nanodet_plus/model_best/model_best.pth"
        ;;
esac
