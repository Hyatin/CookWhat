"""Run in the isolated worker environment with its verified manifest."""

import hashlib
import json
import os
import sys
from pathlib import Path

import PIL

from backend.app.vision.jobs import infer
from backend.app.vision.runtime import load_provider

config = json.loads(Path(os.environ["COOKWHAT_VISION_MANIFEST"]).read_text())
labels = [
    k for k in config["classes"] if config.get("thresholds", {}).get(k, 0) is not None
] + config.get("prototype_enabled", [])
for bank in config.get("prototype_extensions", []):
    labels += bank["prototype_enabled"]
beta = [k for b in config["experimental_extensions"] for k in b["prototype_enabled"]]
assert len(labels) == 52 and len(beta) == 185 and len(set(labels + beta)) == 237
print(PIL.__version__, file=sys.stderr)
print(hashlib.sha256(json.dumps(labels + beta).encode()).hexdigest())
provider = load_provider()
original = provider.encoder.embedding


def measured(image):
    vector = original(image)
    fingerprints.append(hashlib.sha256(vector.tobytes()).hexdigest())
    return vector


provider.encoder.embedding = measured
for name in sys.argv[1:]:
    fingerprints = []
    data = Path(name).read_bytes()
    result = infer(provider, data, lambda *_: None, lambda: False, experimental=True)
    assert "error" not in result
    print(len(fingerprints), ",".join(fingerprints), file=sys.stderr)
    print(
        hashlib.sha256(data).hexdigest(), json.dumps(result, sort_keys=True), flush=True
    )
