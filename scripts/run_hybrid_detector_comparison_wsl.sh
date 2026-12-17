#!/usr/bin/env bash
# Run in Ubuntu WSL with the two existing CUDA environments.
set -euo pipefail
if [[ $# -ne 4 ]]; then
  echo "Usage: $0 APPROVED_COMPARISON_DATA OUTPUT RF_ENV_PYTHON TFLITE_ENV_PYTHON" >&2
  exit 2
fi
root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
data="$(realpath "$1")"
output="$(realpath -m "$2")"
rf_python="$3"
lite_python="$4"
cd "$root"
nvidia-smi --query-gpu=name,driver_version --format=csv
"$rf_python" scripts/prepare_hybrid_detector_training.py rf-detr-nano "$data" "$output/rf-detr-nano"
"$lite_python" scripts/prepare_hybrid_detector_training.py efficientdet-lite0 "$data" "$output/efficientdet-lite0"
