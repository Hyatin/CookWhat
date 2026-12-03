#!/bin/bash
# CookWhat Training Environment Setup Script
# For Ubuntu 24.04 + NVIDIA GPU (WSL2 or native)
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
BUNDLE_DIR="$(dirname "$SCRIPT_DIR")"

echo "=== CookWhat Training Environment Setup ==="
echo ""

# === Step 1: Check system ===
echo "[1/6] Checking system..."
echo "  OS: $(cat /etc/os-release | grep PRETTY_NAME | cut -d= -f2 | tr -d '"')"
echo "  Arch: $(uname -m)"
echo "  Kernel: $(uname -r)"

# === Step 2: Check GPU ===
echo "[2/6] Checking GPU..."
if command -v nvidia-smi &>/dev/null; then
    nvidia-smi --query-gpu=name,memory.total --format=csv,noheader
else
    echo "  WARNING: nvidia-smi not found"
    echo "  GPU check will be done via PyTorch after installation"
fi

# === Step 3: Check Python ===
echo "[3/6] Checking Python..."
python3 --version

# === Step 4: Install PyTorch ===
echo "[4/6] Installing PyTorch..."
echo "  Installing PyTorch 2.0.1 with CUDA 11.8..."
pip install torch==2.0.1+cu118 torchvision==0.15.2+cu118 \
    --extra-index-url https://download.pytorch.org/whl/cu118

# Verify PyTorch CUDA
python3 -c "
import torch
print(f'  PyTorch: {torch.__version__}')
print(f'  CUDA available: {torch.cuda.is_available()}')
if torch.cuda.is_available():
    print(f'  GPU: {torch.cuda.get_device_name(0)}')
    print(f'  VRAM: {torch.cuda.get_device_properties(0).total_mem / 1024**3:.1f} GB')
else:
    print('  WARNING: CUDA not available')
"

# === Step 5: Install YOLOX ===
echo "[5/6] Installing YOLOX..."
YOLOX_DIR="$BUNDLE_DIR/deps/YOLOX"
if [ ! -d "$YOLOX_DIR" ]; then
    git clone https://github.com/Megvii-BaseDetection/YOLOX.git "$YOLOX_DIR"
fi

cd "$YOLOX_DIR"
git checkout v0.3.0
pip install -v -e .
echo "  YOLOX installed: $(git log --oneline -1)"

# === Step 6: Install NanoDet ===
echo "[6/6] Installing NanoDet..."
NANODET_DIR="$BUNDLE_DIR/deps/nanodet"
if [ ! -d "$NANODET_DIR" ]; then
    git clone https://github.com/RangiLyu/nanodet.git "$NANODET_DIR"
fi

cd "$NANODET_DIR"
git checkout v1.0.0-alpha-1
pip install -r requirements.txt
python setup.py develop
echo "  NanoDet installed: $(git log --oneline -1)"

# === Final verification ===
echo ""
echo "=== Verifying installation ==="

python3 -c "
import torch
import yolox
import nanodet

print(f'PyTorch: {torch.__version__}')
print(f'CUDA: {torch.cuda.is_available()}')
print(f'YOLOX: {yolox.__version__}')
print(f'NanoDet: OK')
"

echo ""
echo "=== SETUP COMPLETE ==="
echo ""
echo "Next steps:"
echo "  1. Sanity check:   bash train_yolox_nano_v2.sh --sanity"
echo "  2. Tiny overfit:   bash train_yolox_nano_v2.sh --tiny-overfit"
echo "  3. Full training:  bash train_yolox_nano_v2.sh"
echo ""
echo "Or for NanoDet:"
echo "  1. Sanity check:   bash train_nanodet_plus_v2.sh --sanity"
echo "  2. Tiny overfit:   bash train_nanodet_plus_v2.sh --tiny-overfit"
echo "  3. Full training:  bash train_nanodet_plus_v2.sh"
