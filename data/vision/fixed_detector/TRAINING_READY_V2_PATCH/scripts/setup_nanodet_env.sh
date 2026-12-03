#!/bin/bash
# CookWhat NanoDet Environment Setup
# Creates isolated conda environment: cookwhat-nanodet
# Python 3.10 + PyTorch 1.13.1+cu117 + NanoDet v1.0.0-alpha-1
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
BUNDLE_DIR="$(dirname "$SCRIPT_DIR")"

NANODET_REPO="https://github.com/RangiLyu/nanodet.git"
NANODET_TAG="v1.0.0-alpha-1"
NANODET_SHA="08bad3294608953b1e1a8aacc50f67336420a435"

ENV_NAME="cookwhat-nanodet"

echo "=== CookWhat NanoDet Environment Setup ==="
echo ""

# === Step 0: Check conda ===
echo "[0/7] Checking conda..."
if ! command -v conda &>/dev/null; then
    echo "ERROR: conda not found."
    echo "  Install Miniconda:"
    echo "    wget https://repo.anaconda.com/miniconda/Miniconda3-latest-Linux-x86_64.sh"
    echo "    bash Miniconda3-latest-Linux-x86_64.sh -b -p \$HOME/miniconda3"
    echo "    eval \"\$(~/miniconda3/bin/conda shell.bash hook)\""
    echo "    conda init"
    exit 1
fi
echo "  conda: $(conda --version)"

# === Step 1: Create conda environment ===
echo "[1/7] Creating conda environment '$ENV_NAME' (Python 3.10)..."
if conda env list | grep -q "^${ENV_NAME} "; then
    echo "  Environment '$ENV_NAME' already exists. Removing..."
    conda env remove -n "$ENV_NAME" -y
fi
conda create -n "$ENV_NAME" python=3.10 -y
echo "  Created: $ENV_NAME"

# === Step 2: Activate and install PyTorch ===
echo "[2/7] Installing PyTorch 1.13.1+cu117..."
eval "$(conda shell.bash hook)"
conda activate "$ENV_NAME"

pip install torch==1.13.1+cu117 torchvision==0.14.1+cu117 \
    --extra-index-url https://download.pytorch.org/whl/cu117

python -c "
import torch
print(f'  PyTorch: {torch.__version__}')
print(f'  CUDA available: {torch.cuda.is_available()}')
if torch.cuda.is_available():
    print(f'  GPU: {torch.cuda.get_device_name(0)}')
    print(f'  VRAM: {torch.cuda.get_device_properties(0).total_mem / 1024**3:.1f} GB')
assert torch.cuda.is_available(), 'CUDA not available after PyTorch install'
"

# === Step 3: Install NanoDet from source ===
echo "[3/7] Installing NanoDet from source..."
DEPS_DIR="$BUNDLE_DIR/deps"
NANODET_DIR="$DEPS_DIR/nanodet"

mkdir -p "$DEPS_DIR"

if [ -d "$NANODET_DIR" ]; then
    echo "  NanoDet directory exists, checking integrity..."
    cd "$NANODET_DIR"
    ACTUAL_REMOTE=$(git remote get-url origin 2>/dev/null || echo "NONE")
    if [ "$ACTUAL_REMOTE" != "$NANODET_REPO" ]; then
        echo "  WARNING: Remote mismatch ($ACTUAL_REMOTE). Re-cloning..."
        cd "$DEPS_DIR"
        rm -rf nanodet
        git clone "$NANODET_REPO" nanodet
    else
        DIRTY=$(git status --porcelain 2>/dev/null | wc -l)
        if [ "$DIRTY" -gt 0 ]; then
            echo "  WARNING: Dirty repo ($DIRTY files modified). Resetting..."
            git checkout -- .
            git clean -fd
        fi
    fi
else
    echo "  Cloning NanoDet..."
    git clone "$NANODET_REPO" "$NANODET_DIR"
fi

cd "$NANODET_DIR"
git fetch --tags
git checkout "$NANODET_SHA"
ACTUAL_HEAD=$(git rev-parse HEAD)
if [ "$ACTUAL_HEAD" != "$NANODET_SHA" ]; then
    echo "  ERROR: SHA mismatch after checkout"
    echo "    Expected: $NANODET_SHA"
    echo "    Actual:   $ACTUAL_HEAD"
    exit 1
fi
echo "  NanoDet @ $NANODET_TAG ($NANODET_SHA)"

# === Step 4: Read actual requirements from NanoDet alpha-1 ===
echo "[4/7] Installing NanoDet requirements..."
if [ -f requirements.txt ]; then
    echo "  Found requirements.txt at tag $NANODET_TAG"
    # Install exact requirements from the tag
    pip install -r requirements.txt
else
    echo "  WARNING: No requirements.txt found. Installing known dependencies..."
    pip install pyaml pycocotools pytorch-lightning>=1.4.0 tensorboard termcolor
fi

# === Step 5: Install NanoDet in editable mode ===
echo "[5/7] Installing NanoDet (develop mode)..."
python setup.py develop

# === Step 6: Install extra dependencies ===
echo "[6/7] Installing extra dependencies..."
pip install \
    numpy \
    opencv-python \
    Pillow \
    tqdm \
    onnx \
    onnxruntime

# === Step 7: Verify ===
echo "[7/7] Verifying..."
python -c "
import torch
print(f'  PyTorch: {torch.__version__}')
print(f'  CUDA: {torch.cuda.is_available()}')
try:
    import nanodet
    print(f'  NanoDet: OK')
except ImportError:
    import sys
    sys.path.insert(0, '.')
    import nanodet
    print(f'  NanoDet: OK (from source)')
import pytorch_lightning
print(f'  pytorch-lightning: {pytorch_lightning.__version__}')
"

echo ""
echo "=== NANODET ENVIRONMENT READY ==="
echo ""
echo "Environment: $ENV_NAME"
echo "Python: 3.10"
echo "PyTorch: 1.13.1+cu117"
echo "NanoDet: $NANODET_TAG ($NANODET_SHA)"
echo ""
echo "Activate: conda activate $ENV_NAME"
echo "Deactivate: conda deactivate"
