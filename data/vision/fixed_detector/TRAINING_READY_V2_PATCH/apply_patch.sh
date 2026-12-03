#!/bin/bash
# Apply M2.5C patch to TRAINING_READY_V2
# Validates target directory before copying
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

echo "=== CookWhat M2.5C Patch Application ==="
echo ""

# === Step 1: Determine target ===
TARGET="${1:-.}"
TARGET="$(cd "$TARGET" && pwd)"

echo "Target: $TARGET"
echo ""

# === Step 2: Validate target is TRAINING_READY_V2 ===
echo "[1/5] Validating target directory..."

ERRORS=0

if [ ! -f "$TARGET/README.md" ]; then
    echo "  ERROR: README.md not found"
    ERRORS=$((ERRORS + 1))
fi

if [ ! -d "$TARGET/coco_format" ]; then
    echo "  ERROR: coco_format/ not found"
    ERRORS=$((ERRORS + 1))
fi

if [ ! -d "$TARGET/yolo_format" ]; then
    echo "  ERROR: yolo_format/ not found"
    ERRORS=$((ERRORS + 1))
fi

# Check for dataset images
TRAIN_IMG_COUNT=$(find "$TARGET/yolo_format/images/train" -name "*.jpg" 2>/dev/null | wc -l)
DEV_IMG_COUNT=$(find "$TARGET/yolo_format/images/dev" -name "*.jpg" 2>/dev/null | wc -l)

if [ "$TRAIN_IMG_COUNT" -lt 100 ]; then
    echo "  ERROR: Expected 183 train images, found $TRAIN_IMG_COUNT"
    ERRORS=$((ERRORS + 1))
fi

if [ "$DEV_IMG_COUNT" -lt 20 ]; then
    echo "  ERROR: Expected 44 dev images, found $DEV_IMG_COUNT"
    ERRORS=$((ERRORS + 1))
fi

# Check this is V2, not V1
if [ -d "$TARGET/TRAINING_READY" ] && [ ! -d "$TARGET/TRAINING_READY_V2" ]; then
    echo "  ERROR: This looks like V1, not V2"
    ERRORS=$((ERRORS + 1))
fi

if [ "$ERRORS" -gt 0 ]; then
    echo ""
    echo "FAILED: $ERRORS validation errors. Aborting."
    exit 1
fi

echo "  README.md: OK"
echo "  coco_format/: OK"
echo "  yolo_format/: OK"
echo "  Train images: $TRAIN_IMG_COUNT"
echo "  Dev images: $DEV_IMG_COUNT"

# === Step 3: Backup existing scripts ===
echo "[2/5] Backing up existing scripts..."
if [ -d "$TARGET/scripts" ]; then
    BACKUP_DIR="$TARGET/scripts_v2_backup_$(date +%Y%m%d_%H%M%S)"
    cp -r "$TARGET/scripts" "$BACKUP_DIR"
    echo "  Backed up to: $BACKUP_DIR"
fi

# === Step 4: Copy patch files ===
echo "[3/5] Copying patch files..."

# Copy scripts (overwrite existing)
cp "$SCRIPT_DIR/scripts/setup_yolox_env.sh" "$TARGET/scripts/"
cp "$SCRIPT_DIR/scripts/setup_nanodet_env.sh" "$TARGET/scripts/"
cp "$SCRIPT_DIR/scripts/generate_tiny_split.py" "$TARGET/scripts/"
cp "$SCRIPT_DIR/scripts/train_yolox_nano_v3.sh" "$TARGET/scripts/"
cp "$SCRIPT_DIR/scripts/train_nanodet_plus_v3.sh" "$TARGET/scripts/"

# Copy manifest and README addendum
cp "$SCRIPT_DIR/EXECUTION_MANIFEST.json" "$TARGET/"
cp "$SCRIPT_DIR/README_ADDENDUM.md" "$TARGET/"

# Make scripts executable
chmod +x "$TARGET/scripts/setup_yolox_env.sh"
chmod +x "$TARGET/scripts/setup_nanodet_env.sh"
chmod +x "$TARGET/scripts/train_yolox_nano_v3.sh"
chmod +x "$TARGET/scripts/train_nanodet_plus_v3.sh"

echo "  Scripts copied"
echo "  Manifest copied"
echo "  README addendum copied"

# === Step 5: Verify dataset unchanged ===
echo "[4/5] Verifying dataset unchanged..."
POST_TRAIN_IMG_COUNT=$(find "$TARGET/yolo_format/images/train" -name "*.jpg" | wc -l)
POST_DEV_IMG_COUNT=$(find "$TARGET/yolo_format/images/dev" -name "*.jpg" | wc -l)

if [ "$POST_TRAIN_IMG_COUNT" -ne "$TRAIN_IMG_COUNT" ]; then
    echo "  ERROR: Train image count changed ($TRAIN_IMG_COUNT -> $POST_TRAIN_IMG_COUNT)"
    exit 1
fi

if [ "$POST_DEV_IMG_COUNT" -ne "$DEV_IMG_COUNT" ]; then
    echo "  ERROR: Dev image count changed ($DEV_IMG_COUNT -> $POST_DEV_IMG_COUNT)"
    exit 1
fi

# Verify COCO annotation counts
TRAIN_ANNOS=$(python3 -c "import json; print(len(json.load(open('$TARGET/coco_format/annotations/instances_train.json'))['annotations']))")
DEV_ANNOS=$(python3 -c "import json; print(len(json.load(open('$TARGET/coco_format/annotations/instances_dev.json'))['annotations']))")
echo "  Train: $POST_TRAIN_IMG_COUNT images, $TRAIN_ANNOS annotations (unchanged)"
echo "  Dev: $POST_DEV_IMG_COUNT images, $DEV_ANNOS annotations (unchanged)"

# === Step 6: Print summary ===
echo "[5/5] Done."
echo ""
echo "=== PATCH APPLIED ==="
echo ""
echo "New files:"
echo "  scripts/setup_yolox_env.sh"
echo "  scripts/setup_nanodet_env.sh"
echo "  scripts/generate_tiny_split.py"
echo "  scripts/train_yolox_nano_v3.sh"
echo "  scripts/train_nanodet_plus_v3.sh"
echo "  EXECUTION_MANIFEST.json"
echo "  README_ADDENDUM.md"
echo ""
echo "Dataset: UNCHANGED ($POST_TRAIN_IMG_COUNT train + $POST_DEV_IMG_COUNT dev)"
echo ""
echo "Next steps:"
echo "  1. bash scripts/setup_yolox_env.sh"
echo "  2. conda activate cookwhat-yolox"
echo "  3. bash scripts/train_yolox_nano_v3.sh --sanity"
echo "  4. conda deactivate"
echo "  5. bash scripts/setup_nanodet_env.sh"
echo "  6. conda activate cookwhat-nanodet"
echo "  7. bash scripts/train_nanodet_plus_v3.sh --sanity"
echo "  8. conda deactivate"
