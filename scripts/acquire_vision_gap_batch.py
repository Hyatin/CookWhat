"""Acquire version-pinned grocery photos for high-use classes missing detection data."""
import argparse
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
import csv
from datetime import datetime, timezone
import hashlib
from io import BytesIO
import json
from pathlib import Path
from urllib.parse import quote

from PIL import Image

from backend.app.vision.fixed_detector_v2.hashing import compute_phash
from scripts.acquire_domain_pilot import GROCERY, RAW, REVISION, get

CLASSES = {"Aubergine": "eggplant", "Garlic": "garlic", "Ginger": "ginger", "Leek": "leek",
           "Mushroom": "mushroom", "Onion": "onion"}


def acquire(metadata, historic, holdout, output, mapping=CLASSES, maximum=12):
    with (metadata / "classes.csv").open() as stream:
        classes = {int(r["Class ID (int)"]): r for r in csv.DictReader(stream)}
    old = json.loads(historic.read_text())
    seen_assets = {r["asset"] for r in old}
    digests = {r["sha256"] for r in old}
    near = [int(r["dhash"], 16) for r in old if r.get("dhash")]
    for manifest in holdout:
        for row in map(json.loads, manifest.open()):
            digests.add(row["sha256"])
            if row.get("path"):
                near.append(int(compute_phash(manifest.parent / row["path"]), 16))
    output.mkdir(parents=True, exist_ok=True)
    (output / "images").mkdir(exist_ok=True)
    manifest = output / "assets.jsonl"
    counts = Counter()
    retained = Counter()
    if manifest.exists():
        for row in map(json.loads, manifest.open()):
            seen_assets.add(row["source_asset_id"])
            digests.add(row["sha256"])
            near.append(int(row["phash"], 16))
            retained[row["ingredient_id"]] += 1
    pools = defaultdict(list)
    with (metadata / "train.txt").open() as stream:
        for raw, index, _ in csv.reader(stream):
            label = classes[int(index)]
            key = mapping.get(label["Class Name (str)"]) or mapping.get(label["Coarse Class Name (str)"])
            if key and (key != "mushroom" or label["Class Name (str)"] == "Brown-Cap-Mushroom"):
                asset = "grocery:" + raw
                if asset not in seen_assets and raw.startswith("train/"):
                    pools[key].append((raw, label["Class Name (str)"]))
    pending = []
    for key, items in sorted(pools.items()):
        selected = sorted(items, key=lambda x: hashlib.sha256(x[0].encode()).digest())[:max(36, maximum*3)]
        pending.extend((key, raw, label) for raw, label in selected)
    def fetch(request):
        key, raw, label = request
        try:
            return request, get(RAW + quote(raw)), None
        except (OSError, ValueError) as error:
            return request, None, type(error).__name__
    with manifest.open("a", buffering=1) as stream, ThreadPoolExecutor(max_workers=4) as pool:
        for (key, raw, label), image, error in pool.map(fetch, pending):
            if retained[key] >= maximum:
                continue
            if error:
                counts[error] += 1
                continue
            digest = hashlib.sha256(image).hexdigest()
            if digest in digests:
                counts["exact_duplicate"] += 1
                continue
            try:
                with Image.open(BytesIO(image), formats=["JPEG"]) as decoded:
                    if decoded.width * decoded.height > 20_000_000:
                        counts["size_limit"] += 1
                        continue
                    decoded.verify()
            except (OSError, ValueError):
                counts["invalid_image"] += 1
                continue
            folder = str(Path(raw).parent)
            asset_path = f"images/{digest}.jpg"
            file = output / asset_path
            file.write_bytes(image)
            phash = compute_phash(file)
            if any((int(phash, 16) ^ other).bit_count() <= 6 for other in near):
                file.unlink()
                counts["near_duplicate"] += 1
                continue
            near.append(int(phash, 16))
            digests.add(digest)
            retained[key] += 1
            row = {"source_asset_id": "grocery:" + raw, "source_group_id": "grocery:" + folder,
                   "source_url":f"{GROCERY}/blob/{REVISION}/dataset/{quote(raw)}", "source_revision":REVISION,
                   "creator":"Marcus Klasson et al.", "license":"MIT",
                   "acquired_at":datetime.now(timezone.utc).isoformat(),
                   "license_url":f"{GROCERY}/blob/{REVISION}/LICENSE", "sha256":digest,"phash":phash,
                   "ingredient_id":key,"original_label":label,"path":asset_path,"source_split":"train",
                   "label_origin":"upstream_human_presence_only","quality_grade":"Bronze",
                   "eligible_for_detection_training":False}
            stream.write(json.dumps(row, ensure_ascii=False) + "\n")
    return {"by_class":retained,"retained":sum(retained.values()),"outcomes":counts}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("metadata", "historic", "output"):
        parser.add_argument(name, type=Path)
    parser.add_argument("--holdout", type=Path, action="append", default=[])
    parser.add_argument("--mapping", type=Path)
    parser.add_argument("--maximum", type=int, default=12)
    args = parser.parse_args()
    mapping = json.loads(args.mapping.read_text()) if args.mapping else CLASSES
    print(json.dumps(acquire(args.metadata,args.historic,args.holdout,args.output,mapping,args.maximum),ensure_ascii=False,indent=2))
