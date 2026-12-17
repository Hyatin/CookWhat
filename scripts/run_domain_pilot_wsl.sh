#!/usr/bin/env bash
# Run from the WSL directory containing the extracted original and pilot bundles.
set -euo pipefail
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=2
python=.venv/bin/python
data=pilot-review
frozen=models/domain-presence/historical.json
assets=models/visual-pilot
run=pilot-results
case "${1:-}" in
  setup)
    nvidia-smi
    python3 -m venv .venv
    "$python" -m pip install torch==2.9.1 --index-url https://download.pytorch.org/whl/cu128
    "$python" -m pip install onnxruntime-gpu==1.23.2 tokenizers==0.21.4 fastapi==0.165.1 'numpy>=1.26,<3' 'Pillow>=10'
    ;;
  train)
    decisions="${2:?Enter the path to the exported pilot-decisions.json}"
    reviewer="${3:?Enter the human reviewer name or ID}"
    "$python" scripts/review_domain_pilot.py "$data" --decisions "$decisions" --reviewer "$reviewer"
    domain=("$python" scripts/domain_presence.py --pilot-classes "$data/classes.json")
    "${domain[@]}" validate "$data" "$frozen"
    mkdir -p "$run"
    encoder="$run/vision-fp32.onnx"
    if [ ! -e "$encoder" ]; then ln "$assets/vision-fp32.onnx" "$encoder"; fi
    "$python" -m pip freeze > "$run/environment.txt"
    for split in train calibration; do
      "${domain[@]}" extract "$split" "$data/$split.json" "$encoder" "$frozen" "$run/$split.npz"
    done
    "${domain[@]}" fit "$run/train.npz" "$run/calibration.npz" "$encoder" "$run" --text "$assets/text.onnx" --tokenizer "$assets/tokenizer.json"
    sha256sum "$run/comparison.json" "$run/manifest.json" > "$run/lock.sha256"
    "${domain[@]}" extract test "$data/test.json" "$encoder" "$frozen" "$run/test.npz"
    sha256sum -c "$run/lock.sha256"
    "${domain[@]}" evaluate "$run/test.npz" "$run"
    tar -C "$run" -czf cookwhat-domain-pilot-results.tar.gz comparison.json manifest.json held-out.json environment.txt \
      lock.sha256 linear.npz mlp.npz zero-shot.npy
    ;;
  *) echo "Use: bash scripts/run_domain_pilot_wsl.sh setup | train decisions.json reviewer" >&2; exit 2 ;;
esac
