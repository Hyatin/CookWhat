#!/bin/bash
# CookWhat NanoDet-Plus Training Script v2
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

echo "=== CookWhat NanoDet-Plus Training ($MODE) ==="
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

# === Step 3: Check NanoDet installation ===
echo "[3/7] Checking NanoDet installation..."
if ! python3 -c "import nanodet; print(f'NanoDet installed')" 2>/dev/null; then
    echo "ERROR: NanoDet not installed."
    echo "  Install from source:"
    echo "    git clone https://github.com/RangiLyu/nanodet.git"
    echo "    cd nanodet && pip install -r requirements.txt && python setup.py develop"
    exit 1
fi

NANODET_REV="v1.0.0-alpha-1"
echo "  Expected NanoDet revision: $NANODET_REV"
echo "  Verify: cd nanodet && git log --oneline -1"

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
WEIGHTS_FILE="$WEIGHTS_DIR/nanodet-plus-m_320.pth"

if [ -f "$WEIGHTS_FILE" ]; then
    ACTUAL_SHA256=$(sha256sum "$WEIGHTS_FILE" | cut -d' ' -f1)
    echo "  Found: $WEIGHTS_FILE"
    echo "  SHA-256: ${ACTUAL_SHA256:0:16}..."
else
    echo "  Downloading pretrained weights..."
    mkdir -p "$WEIGHTS_DIR"
    wget -q -O "$WEIGHTS_FILE" \
        "https://github.com/RangiLyu/nanodet/releases/download/v1.0.0-alpha-1/nanodet-plus-m_320.pth"
    ACTUAL_SHA256=$(sha256sum "$WEIGHTS_FILE" | cut -d' ' -f1)
    echo "  Downloaded: $WEIGHTS_FILE"
    echo "  SHA-256: ${ACTUAL_SHA256:0:16}..."
fi

# === Step 6: Setup NanoDet workspace ===
echo "[6/7] Setting up NanoDet workspace..."
NANODET_WORKDIR="$BUNDLE_DIR/nanodet_workspace"
mkdir -p "$NANODET_WORKDIR"

# Link dataset
mkdir -p "$NANODET_WORKDIR/datasets"
ln -sfn "$DATASET_DIR" "$NANODET_WORKDIR/datasets/cookwhat"

# Copy config
cp "$SCRIPT_DIR/cookwhat_nanodet_plus.yml" "$NANODET_WORKDIR/config/cookwhat_nanodet_plus.yml"

# Copy pretrained weights
mkdir -p "$NANODET_WORKDIR/weights"
cp "$WEIGHTS_FILE" "$NANODET_WORKDIR/weights/nanodet-plus-m_320.pth"

echo "  Workspace: $NANODET_WORKDIR"

# === Step 7: Run training ===
echo "[7/7] Running $MODE..."

cd "$NANODET_WORKDIR"

case $MODE in
    sanity)
        echo ""
        echo "=== SANITY CHECK ==="
        echo "Verifying: dataset loads, model builds, forward/backward works"
        echo ""

        python3 -c "
import sys
sys.path.insert(0, '.')
import yaml
from nanodet.model import build_model
from nanodet.data import build_dataset, build_dataloader

print('1. Loading config...')
with open('config/cookwhat_nanodet_plus.yml') as f:
    cfg = yaml.safe_load(f)
print(f'   Config: {cfg[\"model\"][\"arch\"][\"name\"]}')

print('2. Building dataset...')
dataset = build_dataset(cfg['data']['train'])
print(f'   Dataset: {len(dataset)} images')

print('3. Creating data loader...')
loader = build_dataloader(dataset, cfg['device'], batch_size=2)
print(f'   DataLoader: {len(loader)} batches')

print('4. Building model...')
model = build_model(cfg['model'])
print(f'   Model: {sum(p.numel() for p in model.parameters())/1e6:.2f}M params')

print('5. Testing forward pass...')
import torch
batch = next(iter(loader))
imgs = batch['img']
targets = batch
print(f'   Input: {imgs.shape}')
with torch.no_grad():
    outputs = model(imgs)
print(f'   Forward pass: OK')

print('6. Testing backward pass...')
loss = sum(o.sum() for o in outputs if o is not None)
loss.backward()
print(f'   Backward pass: OK')

print('7. Loading evaluator...')
from nanodet.evaluator import build_evaluator
evaluator = build_evaluator(cfg['evaluator'], cfg['data']['val'])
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
        TINY_DIR="$NANODET_WORKDIR/datasets/cookwhat_tiny"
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
        python3 tools/train.py config/cookwhat_nanodet_plus_tiny.yml

        echo ""
        echo "=== TINY OVERFIT TEST COMPLETE ==="
        echo "Check: loss should have decreased significantly"
        echo "Checkpoint: $NANODET_WORKDIR/workspace/cookwhat_nanodet_plus/model_best/model_best.pth"

        ;;
    full)
        echo ""
        echo "=== FULL TRAINING ==="
        echo "Training for 300 epochs on full dataset"
        echo ""

        python3 tools/train.py config/cookwhat_nanodet_plus.yml

        echo ""
        echo "=== FULL TRAINING COMPLETE ==="
        echo "Best checkpoint: $NANODET_WORKDIR/workspace/cookwhat_nanodet_plus/model_best/model_best.pth"
        echo ""
        echo "Next steps:"
        echo "  1. Evaluate: bash eval_nanodet_plus.sh"
        echo "  2. Export:   bash export_nanodet_plus.sh"
        echo "  3. Copy to Pi: See README.md section 'Artifacts to Return'"
        ;;
esac
