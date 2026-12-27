import hashlib
import json
import os
import resource
import sys
import time
from pathlib import Path

from backend.app.vision.jobs import infer
from backend.app.vision.runtime import load_provider

root = Path(sys.argv[1]).resolve()
config = json.loads(Path(os.environ["COOKWHAT_VISION_MANIFEST"]).read_text())
labels = (
    set(config["classes"])
    | {
        k
        for b in config.get("prototype_extensions", [])
        + config["experimental_extensions"]
        for k in b["prototype_enabled"]
    }
    | set(config.get("prototype_enabled", []))
)
print(len(labels), file=sys.stderr)
model = load_provider()
seen = set()
for name, split in [("eval-v1.json", "frozen"), ("eval-quality-v2.json", "test")]:
    for row in json.loads((root / "data/vision/open_vocab" / name).read_text()):
        if row["split"] != split or row["sha256"] in seen:
            continue
        data = (root / row["path"]).read_bytes()
        sha = hashlib.sha256(data).hexdigest()
        assert sha == row["sha256"], row["path"]
        seen.add(sha)
        now = time.monotonic()
        result = infer(model, data, lambda *_: None, lambda: False, experimental=True)
        assert "error" not in result
        print(
            json.dumps(
                [
                    sha,
                    sorted(set(row["labels"]) & labels),
                    result,
                    round(time.monotonic() - now, 3),
                    resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
                ]
            ),
            flush=True,
        )
