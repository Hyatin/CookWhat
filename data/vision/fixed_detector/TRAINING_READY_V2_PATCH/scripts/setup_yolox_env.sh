#!/bin/bash
# CookWhat YOLOX Environment Setup
# Creates isolated conda environment: cookwhat-yolox
# Python 3.10 + PyTorch 2.0.1+cu118 + YOLOX v0.3.0
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
BUNDLE_DIR="$(dirname "$SCRIPT_DIR")"

YOLOX_REPO="https://github.com/Megvii-BaseDetection/YOLOX.git"
YOLOX_TAG="v0.3.0"
YOLOX_SHA="419778480ab6ec0590e5d3831b3afb3b46ab2aa3"

ENV_NAME="cookwhat-yolox"

echo "=== CookWhat YOLOX Environment Setup ==="
echo ""

# === Step 0: Check conda ===
echo "[0/6] Checking conda..."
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
echo "[1/6] Creating conda environment '$ENV_NAME' (Python 3.10)..."
if conda env list | grep -q "^${ENV_NAME} "; then
    echo "  Environment '$ENV_NAME' already exists. Removing..."
    conda env remove -n "$ENV_NAME" -y
fi
conda create -n "$ENV_NAME" python=3.10 -y
echo "  Created: $ENV_NAME"

# === Step 2: Activate and install PyTorch ===
echo "[2/6] Installing PyTorch 2.0.1+cu118..."
eval "$(conda shell.bash hook)"
conda activate "$ENV_NAME"

pip install torch==2.0.1+cu118 torchvision==0.15.2+cu118 \
    --extra-index-url https://download.pytorch.org/whl/cu118

python -c "
import torch
print(f'  PyTorch: {torch.__version__}')
print(f'  CUDA available: {torch.cuda.is_available()}')
if torch.cuda.is_available():
    print(f'  GPU: {torch.cuda.get_device_name(0)}')
    print(f'  VRAM: {torch.cuda.get_device_properties(0).total_mem / 1024**3:.1f} GB')
assert torch.cuda.is_available(), 'CUDA not available after PyTorch install'
"

# === Step 3: Install YOLOX from source ===
echo "[3/6] Installing YOLOX from source..."
DEPS_DIR="$BUNDLE_DIR/deps"
YOLOX_DIR="$DEPS_DIR/YOLOX"

mkdir -p "$DEPS_DIR"

if [ -d "$YOLOX_DIR" ]; then
    echo "  YOLOX directory exists, checking integrity..."
    cd "$YOLOX_DIR"
    ACTUAL_REMOTE=$(git remote get-url origin 2>/dev/null || echo "NONE")
    if [ "$ACTUAL_REMOTE" != "$YOLOX_REPO" ]; then
        echo "  WARNING: Remote mismatch ($ACTUAL_REMOTE). Re-cloning..."
        cd "$DEPS_DIR"
        rm -rf YOLOX
        git clone "$YOLOX_REPO" YOLOX
    else
        DIRTY=$(git status --porcelain 2>/dev/null | wc -l)
        if [ "$DIRTY" -gt 0 ]; then
            echo "  WARNING: Dirty repo ($DIRTY files modified). Resetting..."
            git checkout -- .
            git clean -fd
        fi
    fi
else
    echo "  Cloning YOLOX..."
    git clone "$YOLOX_REPO" "$YOLOX_DIR"
fi

cd "$YOLOX_DIR"
git fetch --tags
git checkout "$YOLOX_SHA"
ACTUAL_HEAD=$(git rev-parse HEAD)
if [ "$ACTUAL_HEAD" != "$YOLOX_SHA" ]; then
    echo "  ERROR: SHA mismatch after checkout"
    echo "    Expected: $YOLOX_SHA"
    echo "    Actual:   $ACTUAL_HEAD"
    exit 1
fi
echo "  YOLOX @ $YOLOX_TAG ($YOLOX_SHA)"

pip install -v -e .
echo "  YOLOX installed"

# === Step 4: Install YOLOX extra dependencies ===
echo "[4/6] Installing extra dependencies..."
pip install \
    numpy \
    opencv-python \
    Pillow \
    pycocotools \
    tqdm \
    tensorboard \
    thop \
    onnx \
    onnxruntime \
    matplotlib

# === Step 5: Verify ===
echo "[5/6] Verifying..."
python -c "
import torch
import yolox
print(f'  PyTorch: {torch.__version__}')
print(f'  CUDA: {torch.cuda.is_available()}')
print(f'  YOLOX: OK')
"

# === Step 6: Print summary ===
echo "[6/6] Done."
echo ""
echo "=== YOLOX ENVIRONMENT READY ==="
echo ""
echo "Environment: $ENV_NAME"
echo "Python: 3.10"
echo "PyTorch: 2.0.1+cu118"
echo "YOLOX: $YOLOX_TAG ($YOLOX_SHA)"
echo ""
echo "Activate: conda activate $ENV_NAME"
echo "Deactivate: conda deactivate"
