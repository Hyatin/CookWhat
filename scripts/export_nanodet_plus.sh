#!/bin/bash
# CookWhat NanoDet-Plus ONNX Export Script
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
BUNDLE_DIR="$(dirname "$SCRIPT_DIR")"
NANODET_WORKDIR="$BUNDLE_DIR/nanodet_workspace"

echo "=== CookWhat NanoDet-Plus ONNX Export ==="
echo ""

# Check checkpoint exists
CKPT="$NANODET_WORKDIR/workspace/cookwhat_nanodet_plus/model_best/model_best.pth"
if [ ! -f "$CKPT" ]; then
    echo "ERROR: Checkpoint not found at $CKPT"
    echo "  Run full training first: bash train_nanodet_plus_v2.sh"
    exit 1
fi

cd "$NANODET_WORKDIR"

echo "Exporting to ONNX..."
python3 tools/export.py config/cookwhat_nanodet_plus.yml "$CKPT" --output weights/nanodet_plus_cookwhat.onnx

ONNX_FILE="weights/nanodet_plus_cookwhat.onnx"

if [ -f "$ONNX_FILE" ]; then
    echo ""
    echo "=== EXPORT COMPLETE ==="
    echo "ONNX model: $NANODET_WORKDIR/$ONNX_FILE"
    echo ""

    # Verify ONNX
    echo "Verifying ONNX model..."
    python3 -c "
import onnx
import onnxruntime as ort
import numpy as np

print('1. Loading ONNX model...')
model = onnx.load('$ONNX_FILE')
onnx.checker.check_model(model)
print('   ONNX checker: PASS')

print('2. Checking input/output...')
session = ort.InferenceSession('$ONNX_FILE')
input_info = session.get_inputs()[0]
output_info = session.get_outputs()
print(f'   Input: {input_info.name} {input_info.shape}')
for o in output_info:
    print(f'   Output: {o.name} {o.shape}')

print('3. Testing inference...')
dummy = np.random.randn(1, 3, 416, 416).astype(np.float32)
outputs = session.run(None, {input_info.name: dummy})
print(f'   Inference: OK (outputs: {len(outputs)})')

print()
print('=== ONNX VERIFICATION PASSED ==='
"

    # SHA-256
    SHA256=$(sha256sum "$ONNX_FILE" | cut -d' ' -f1)
    echo ""
    echo "SHA-256: $SHA256"
    echo "$SHA256  $ONNX_FILE" > weights/checksums_nanodet.sha256
    echo "Checksum saved: weights/checksums_nanodet.sha256"
else
    echo "ERROR: ONNX export failed"
    exit 1
fi
