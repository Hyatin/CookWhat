import hashlib
import json
import sys
from pathlib import Path

from PIL import Image

from backend.app.vision.jobs import prepare_photo
from backend.app.vision.providers.presence_policy import regions

root = Path(sys.argv[2]).resolve()
strategy = json.loads((Path(sys.argv[1]) / "beta-review-policy.json").read_text())["regions"]
try:
    from backend.app.vision.providers.preprocessing import encoder_resize
except ImportError:

    def encoder_resize(image):
        return image.resize((224, 224), Image.Resampling.BICUBIC)


paths = {
    root / r["path"]
    for f in (root / "data/vision/open_vocab").glob("eval*.json")
    for r in json.loads(f.read_text())
    if r["split"] in ("frozen", "test")
}
paths.update(root.glob("*fridge*"))
for p in sorted(paths):
    with prepare_photo(p.read_bytes()) as im:
        hashes = [hashlib.sha256(im.tobytes()).hexdigest()]
        for x in [im, *regions(im, strategy)]:
            with encoder_resize(x) as y:
                hashes.append(hashlib.sha256(y.tobytes()).hexdigest())
        print(p.name, *hashes)
