"""Use the published natural-image holdout splits as weakly exhaustive class evidence."""
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
import hashlib
from io import BytesIO
import json
from pathlib import Path
from urllib.parse import quote
from urllib.request import urlopen

from PIL import Image

from scripts.build_vision300_beta_fixture import perceptual
from scripts.stage_siglip_extended_holdout import ROOT, ROSTER
from scripts.vision_siglip_expansion import digest, write

REV = "fc80ba90f803d79d0383df52c5a4ac5de99ff6fc"
UPSTREAM = "https://github.com/marcusklasson/GroceryStoreDataset"
RAW = f"https://raw.githubusercontent.com/marcusklasson/GroceryStoreDataset/{REV}/dataset"
OUTPUT = ROOT / "grocery-holdout"


def fetch(row):
    path = OUTPUT / row["path"]
    try:
        if not path.exists():
            with urlopen(f"{RAW}/{quote(row['original_path'])}", timeout=15) as response:
                data = response.read(8 * 1024 * 1024 + 1)
            if len(data) > 8 * 1024 * 1024:
                return None
            with Image.open(BytesIO(data), formats=["JPEG", "PNG"]) as image:
                if image.width * image.height > 25_000_000:
                    return None
                image.verify()
            temporary = path.with_suffix(".part")
            temporary.write_bytes(data)
            temporary.replace(path)
        return row
    except (OSError, ValueError, SyntaxError):
        return None


def run():
    holdout = ROOT / "extended-holdout"
    index = json.loads((holdout / "training-phash.json").read_text())
    known_hashes, known_phash = set(index), set(index.values())
    for directory in (holdout, ROOT / "openimages-validation"):
        for record in json.loads((directory / "assets.json").read_text()):
            if record["status"] == "validation_only":
                known_hashes.add(record["sha256"])
                known_phash.add(record["phash"])
    frozen = [ROSTER.parent / r["path"] for r in map(json.loads, ROSTER.read_text().splitlines())]
    frozen.extend(Path(p) for p in ("assortment-healthy-food-fridge(1).jpg", "arrangement-different-foods-organized-fridge.webp"))
    known_hashes.update(digest(p) for p in frozen)
    known_phash.update(perceptual(p)[0] for p in frozen)

    classes = set(json.loads((ROOT / "bulk-02/results/fit.json").read_text())["classes"])
    classes.update({"orange", "lime", "plain_yogurt"})
    aliases = {}
    for path in [Path("data/staging/vision-100/grocery-map.json"),
                 *sorted(Path("data/staging/vision-reevaluation").glob("grocery-gap-v*-map.json"))]:
        aliases.update(json.loads(path.read_text()))
    chosen = []
    counts, groups = Counter(), Counter()
    for filename in ("test.txt", "val.txt"):
        for line in (OUTPUT / filename).read_text().splitlines():
            original = line.split(",", 1)[0].strip()
            parts = original.split("/")
            if len(parts) not in (4, 5) or parts[0] != filename.removesuffix(".txt"):
                continue
            label = aliases.get(parts[-2], aliases.get(parts[2]))
            group = "grocery:" + "/".join(parts[:-1])
            if label not in classes or counts[label] >= 6 or groups[group] >= 4:
                continue
            counts[label] += 1
            groups[group] += 1
            identifier = hashlib.sha256(original.encode()).hexdigest()[:16]
            chosen.append(dict(image_id=f"grocery-{identifier}", positive=[label], known_absent=[],
                               source_group_id=group, original_path=original, path=f"images/{identifier}.jpg",
                               creator="Marcus Klasson et al.", complete_scene=False,
                               source_url=f"{UPSTREAM}/blob/{REV}/dataset/{quote(original)}",
                               license_url=f"{UPSTREAM}/blob/{REV}/LICENSE",
                               annotation_source="Grocery Store Dataset official natural-image holdout"))
    (OUTPUT / "images").mkdir(exist_ok=True)
    records = []
    with ThreadPoolExecutor(max_workers=5) as pool:
        for row in pool.map(fetch, chosen):
            if row is None:
                continue
            path = OUTPUT / row["path"]
            sha = digest(path)
            phash = perceptual(path)[0]
            if sha in known_hashes or any((phash ^ previous).bit_count() <= 6 for previous in known_phash):
                continue
            known_hashes.add(sha)
            known_phash.add(phash)
            records.append(dict(row, sha256=sha, phash=phash, status="validation_only"))
    write(OUTPUT / "assets.json", records)
    summary = dict(images=len(records), positive=dict(Counter(k for r in records for k in r["positive"])))
    write(OUTPUT / "summary.json", summary)
    return summary


if __name__ == "__main__":
    print(json.dumps(run(), ensure_ascii=False))
