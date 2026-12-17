"""Bounded acquisition for the first CookWhat domain presence pilot."""
import argparse
import csv
import hashlib
import html
import io
import json
import re
import sys
import urllib.parse
import urllib.request
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from backend.app.vision.fixed_detector_v2.hashing import compute_phash

REVISION = "fc80ba90f803d79d0383df52c5a4ac5de99ff6fc"
GROCERY = "https://github.com/marcusklasson/GroceryStoreDataset"
RAW = f"https://raw.githubusercontent.com/marcusklasson/GroceryStoreDataset/{REVISION}/dataset/"
MAPPING = {"Aubergine": "eggplant", "Carrots": "carrot", "Cucumber": "黄瓜", "Garlic": "garlic",
           "Ginger": "ginger", "Leek": "leek", "Lemon": "lemon", "Mushroom": "mushroom",
           "Onion": "onion", "Pepper": "bell_pepper", "Potato": "potato", "Tomato": "tomato",
           "Broccoli": "broccoli", "Egg": "egg"}
QUERIES = {"broccoli": "Category:Broccoli", "egg": "Category:Chicken eggs", "onion": "Category:Onions",
           "garlic": "Category:Garlic", "tomato": "Category:Tomatoes", "potato": "Category:Potatoes",
           "carrot": "Category:Carrots", "bell_pepper": "Category:Bell peppers"}
OID_CLASSES = ("bell_pepper", "broccoli", "carrot", "chicken", "egg", "mushroom", "potato", "tomato")
MAX_BYTES = 8 * 1024 * 1024
USER_AGENT = "CookWhatDatasetPilot/1.1 (https://hyatin.com/cook; small license-audited research dataset)"
EXCLUDE_TITLES = re.compile(r"cooked|boiled|fried|soup|salad|pizza|dish|chick\b|hatching|nest|bird|draw|diagram|logo|recipe",
                            re.IGNORECASE)


def get(url, limit=MAX_BYTES):
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(request, timeout=16) as response:
        payload = response.read(limit + 1)
    if len(payload) > limit:
        raise ValueError("response exceeds byte cap")
    return payload


def grocery(metadata):
    classes = {int(row["Class ID (int)"]): row for row in csv.DictReader((metadata / "classes.csv").open())}
    for split, budget in (("train", 24), ("val", 10), ("test", 14)):
        groups = defaultdict(list)
        for row in csv.reader((metadata / f"{split}.txt").read_text().splitlines()):
            path, index, _ = row
            record = classes[int(index)]
            key = MAPPING.get(record["Coarse Class Name (str)"])
            if not key:
                continue
            if key == "mushroom" and record["Class Name (str)"] != "Brown-Cap-Mushroom":
                continue
            if key == "bell_pepper" and "Bell-Pepper" not in path:
                continue
            groups[key].append((path, record["Class Name (str)"]))
        for key, items in groups.items():
            items.sort()
            for index in range(min(budget, len(items))):
                path, label = items[index * len(items) // min(budget, len(items))]
                quoted = urllib.parse.quote(path)
                asset = "grocery:" + path
                parent = str(Path(path).parent)
                # The upstream split is honored even when the exact capture ID is unavailable.
                scene = "grocery:" + parent + ":" + str((int(re.search(r"(\d+)\.jpg$", path)[1]) - 1) // 5)
                yield dict(asset=asset, scene=scene, instance=scene, domain="grocery", original_url=RAW + quoted,
                           source=f"{GROCERY}/blob/{REVISION}/dataset/{quoted}", creator="Marcus Klasson et al.",
                           license="MIT", license_url=f"{GROCERY}/blob/{REVISION}/LICENSE",
                           source_labels=[key], source_label_raw=label, label_evidence="upstream_human_fine_class",
                           suggested_split={"train": "train", "val": "calibration", "test": "test"}[split])


def commons():
    for key, category in QUERIES.items():
        params = dict(action="query", generator="categorymembers", gcmtitle=category, gcmtype="file",
                      gcmlimit=30, prop="imageinfo", iiprop="url|extmetadata|size|mime|sha1", format="json")
        try:
            response = json.loads(get("https://commons.wikimedia.org/w/api.php?" + urllib.parse.urlencode(params)))
        except (OSError, ValueError) as error:
            print(category, str(error), flush=True)
            continue
        def value(info, name):
            return html.unescape(re.sub(r"<[^>]*>", "", info["extmetadata"].get(name, {}).get("value", ""))).strip()
        eligible = 0
        for page in response.get("query", {}).get("pages", {}).values():
            if not page.get("imageinfo") or EXCLUDE_TITLES.search(page["title"]):
                continue
            info = page["imageinfo"][0]
            license_url = value(info, "LicenseUrl")
            creator = value(info, "Artist")
            if (not re.match(r"https?://creativecommons.org/(licenses/by(?:-sa)?/|publicdomain/zero/)", license_url)
                    or not creator or info["mime"] != "image/jpeg" or info["size"] > MAX_BYTES
                    or info["width"] * info["height"] > 20_000_000 or value(info, "Restrictions")):
                continue
            asset = f"commons:{page['pageid']}"
            scene = "commons:" + creator
            yield dict(asset=asset, instance=asset, scene=scene, domain="public", original_url=info["url"],
                       source=info["descriptionurl"], creator=creator, license=value(info, "LicenseShortName"),
                       license_url=license_url, source_labels=[key], source_label_raw=page["title"],
                       source_sha1=info.get("sha1"), label_evidence="commons_category_hint", suggested_split="review")
            eligible += 1
            if eligible >= 12:
                break


def open_images():
    base = ROOT / "data/vision/fixed_detector_v2"
    source = json.loads((base / "releases/sprint01-b-r1/review_ledger.json").read_text())
    records = {row["asset_id"]: row for row in source if row["eligible_license"] and row["decision"] != "QUARANTINE"}
    counts = Counter()
    for row in json.loads((base / "candidate_manifest.json").read_text()):
        evidence = records.get(row["asset_id"])
        labels = [OID_CLASSES[i] for i in row["class_ids"]]
        if (not evidence or not labels or not set(labels) <= set(MAPPING.values()) or row["split_lock"]
                or any(counts[key] >= 12 for key in labels)):
            continue
        for key in labels:
            counts[key] += 1
        asset = "open_images:" + evidence["source_asset_id"]
        scene = str(row["group_id"] or asset)
        yield dict(asset=asset, instance=scene, scene=scene, domain="public", original_url=evidence["original_url"],
                   source=evidence["landing_page"], creator=evidence["creator"], license="CC BY 2.0",
                   license_url=evidence["license_url"], source_labels=labels, source_label_raw=labels,
                   label_evidence="open_images_human_boxes_incomplete", local=str(ROOT / row["candidate_path"]),
                   expected_sha256=evidence["sha256"], suggested_split="review")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("metadata", type=Path)
    parser.add_argument("frozen", type=Path)
    parser.add_argument("--source", choices=("grocery", "commons", "open_images"), nargs="+",
                        default=["grocery", "commons", "open_images"])
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    (args.output / "images").mkdir(exist_ok=True)
    frozen_data = json.loads(args.frozen.read_text())
    manifest_path = args.output / "candidates.json"
    records = json.loads(manifest_path.read_text()) if manifest_path.exists() else []
    known = {row["asset"] for row in records}
    shas = set(frozen_data) | {row["sha256"] for row in records}
    hashes = [int(value, 16) for value in frozen_data.values()] + [int(row["dhash"], 16) for row in records]
    factories = {"grocery": lambda: grocery(args.metadata), "commons": commons, "open_images": open_images}
    outcomes = Counter()
    def fetch(row):
        try:
            data = Path(row["local"]).read_bytes() if "local" in row else get(row["original_url"])
            sha = hashlib.sha256(data).hexdigest()
            if "expected_sha256" in row and sha != row["expected_sha256"]:
                return None, "asset_hash"
            with Image.open(io.BytesIO(data), formats=["JPEG", "PNG", "WEBP"]) as image:
                if image.width * image.height > 20_000_000 or getattr(image, "is_animated", False):
                    return None, "format"
                image.load()
                image_format = image.format.lower()
            return (data, sha, image_format), None
        except (OSError, ValueError, Image.DecompressionBombError) as exc:
            return None, type(exc).__name__

    for source in args.source:
        pending = [row for row in factories[source]() if row["asset"] not in known]
        with ThreadPoolExecutor(max_workers=4) as executor:
            for row, (download, error) in zip(pending, executor.map(fetch, pending)):
                if error:
                    outcomes[source, error] += 1
                    continue
                data, sha, image_format = download
                if sha in shas:
                    outcomes[source, "exact_duplicate"] += 1
                    continue
                relative = Path("images") / f"{sha[:24]}.{image_format}"
                path = args.output / relative
                path.write_bytes(data)
                dhash = compute_phash(path)
                value = int(dhash, 16)
                if any((value ^ existing).bit_count() <= 6 for existing in hashes):
                    path.unlink()
                    outcomes[source, "near_duplicate"] += 1
                    continue
                row.pop("local", None)
                row.update(path=str(relative), sha256=sha, dhash=dhash, provider=source, review="pending")
                shas.add(sha)
                hashes.append(value)
                records.append(row)
                outcomes[source, "retained"] += 1
        manifest_path.write_text(json.dumps(records, ensure_ascii=False, indent=2) + "\n")
        print(source, {key[1]: count for key, count in outcomes.items() if key[0] == source}, flush=True)


if __name__ == "__main__":
    main()
