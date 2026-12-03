#!/usr/bin/env bash
# Run in the pinned official YOLO-World checkout with its export environment active.
set -euo pipefail

cookwhat="$(realpath "${1:?Pass the CookWhat checkout path}")"
output="$(realpath -m "${2:?Pass a new export directory}")"
revision=4f70adbaacf5685bd9ec5bea85f1f91057f6fc0b
test "$(git rev-parse HEAD)" = "$revision"
mkdir -p "$output"
weight=yolo_world_v2_s_obj365v1_goldg_pretrain-55b943ea.pth
url="https://huggingface.co/wondervictor/YOLO-World/resolve/4340b03f4f59f46279a6581bbb818e0f77765d4d/$weight"
if [[ ! -f "$output/$weight" ]]; then
    curl -fL --retry 2 "$url" -o "$output/$weight.part"
    mv "$output/$weight.part" "$output/$weight"
fi
(cd "$output" && printf '%s  %s\n' 55b943ea2643f716f012243a66e49f7f0b12c216a01230ccc9c99e4e128da1a6 "$weight" | sha256sum -c -)
prompts="$cookwhat/data/vision/open_vocab/prompts-v1.json"
python - "$prompts" "$output/texts.json" <<'PY'
import json, sys
from pathlib import Path
source, dest = map(Path, sys.argv[1:])
dest.write_text(json.dumps([[v] for v in json.loads(source.read_text()).values()]))
PY
config=configs/pretrain/yolo_world_v2_s_vlpan_bn_2e-3_100e_4x8gpus_obj365v1_goldg_train_lvis_minival.py
PYTHONPATH=. python deploy/export_onnx.py "$config" "$output/$weight" \
    --custom-text "$output/texts.json" --img-size 640 --device cuda:0 \
    --backend onnxruntime --opset 11 --score-threshold 0.25 --work-dir "$output"
python - "$prompts" "$output/${weight%.pth}.onnx" "$revision" <<'PY'
import hashlib, json, sys
from pathlib import Path
prompts, model = map(Path, sys.argv[1:3])
def sha(path):
    digest = hashlib.sha256()
    with path.open('rb') as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b''):
            digest.update(chunk)
    return digest.hexdigest()
model.with_suffix(".json").write_text(json.dumps({
    "prompts_sha256": sha(prompts), "model_sha256": sha(model), "upstream_commit": sys.argv[3]
}, indent=2))
PY
python -m pip freeze > "$output/export-env.txt"
