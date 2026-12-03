#!/bin/bash
# CookWhat NanoDet-Plus Evaluation Script
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
BUNDLE_DIR="$(dirname "$SCRIPT_DIR")"
NANODET_WORKDIR="$BUNDLE_DIR/nanodet_workspace"

echo "=== CookWhat NanoDet-Plus Evaluation ==="
echo ""

# Check checkpoint exists
CKPT="$NANODET_WORKDIR/workspace/cookwhat_nanodet_plus/model_best/model_best.pth"
if [ ! -f "$CKPT" ]; then
    echo "ERROR: Checkpoint not found at $CKPT"
    echo "  Run full training first: bash train_nanodet_plus_v2.sh"
    exit 1
fi

cd "$NANODET_WORKDIR"

echo "Evaluating on dev set..."
python3 tools/eval.py config/cookwhat_nanodet_plus.yml "$CKPT"

echo ""
echo "=== EVALUATION COMPLETE ==="
echo ""
echo "Metrics to report:"
echo "  - mAP@0.5"
echo "  - mAP@0.5:0.95"
echo "  - Precision"
echo "  - Recall"
echo "  - Per-class AP"
