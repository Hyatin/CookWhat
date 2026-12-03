#!/bin/bash
# CookWhat YOLOX-Nano Evaluation Script
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
BUNDLE_DIR="$(dirname "$SCRIPT_DIR")"
YOLOX_WORKDIR="$BUNDLE_DIR/yolox_workspace"

echo "=== CookWhat YOLOX-Nano Evaluation ==="
echo ""

# Check checkpoint exists
CKPT="$YOLOX_WORKDIR/YOLOX_outputs/cookwhat_yolox_nano/best_ckpt.pth"
if [ ! -f "$CKPT" ]; then
    echo "ERROR: Checkpoint not found at $CKPT"
    echo "  Run full training first: bash train_yolox_nano_v2.sh"
    exit 1
fi

cd "$YOLOX_WORKDIR"

echo "Evaluating on dev set..."
python3 -m yolox.tools.eval \
    -f exps/cookwhat_yolox_nano.py \
    -c "$CKPT" \
    -b 16 \
    --conf 0.001 \
    --nms 0.65

echo ""
echo "=== EVALUATION COMPLETE ==="
echo ""
echo "Metrics to report:"
echo "  - mAP@0.5"
echo "  - mAP@0.5:0.95"
echo "  - Precision"
echo "  - Recall"
echo "  - Per-class AP"
