#!/usr/bin/env bash
# Portable web and domain suite. Historical model fixtures are separate.
set -euo pipefail
cd "$(git rev-parse --show-toplevel)"
export OMP_NUM_THREADS=1 MKL_NUM_THREADS=1 HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1
python -m compileall -q backend scripts tests
git ls-files -z '*.js' '*.mjs' | xargs -0 -n1 node --check
git ls-files -z '*.sh' | xargs -0 -n1 bash -n
python -m pytest -q -p no:cacheprovider --ignore=tests/vision --ignore=tests/test_open_vocab.py "$@"
