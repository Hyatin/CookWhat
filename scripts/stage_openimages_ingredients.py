"""Find and retrieve only mapped Open Images training assets, with per-image provenance."""
import argparse
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
import csv
import hashlib
import io
import json
from pathlib import Path
import urllib.request

from PIL import Image


def plan(args):
    with args.classes.open(newline="") as stream:
        class_ids = {name: key for key, name in csv.reader(stream)}
    rules = json.loads(args.mapping.read_text())["openimages_v7"]
    taxonomy = {row["ingredient_id"] for row in json.loads(args.taxonomy.read_text())["classes"]}
    assert all(value[0] in taxonomy for value in rules.values())
    accepted = {class_ids[name]: (name, *rule) for name, rule in rules.items()}
    excluded = {r["image_id"] for manifest in args.exclude_manifest
                for r in map(json.loads, manifest.open())}
    by_class, annotations = defaultdict(set), defaultdict(list)
    with args.boxes.open(newline="") as stream:
        next(stream)
        for line in stream:
            image, source, mid, score, x1, x2, y1, y2, occluded, truncated, grouped, depicted, inside = line.rstrip().split(",")
            if mid not in accepted or image in excluded:
                continue
            if depicted != "0" or grouped != "0" or not (0 <= float(x1) < float(x2) <= 1 and 0 <= float(y1) < float(y2) <= 1):
                continue
            label, key, decision = accepted[mid]
            by_class[mid].add(image)
            annotations[image].append({"source_label": label, "mid": mid, "ingredient_id": key,
                                       "mapping": decision, "source": source, "confidence": float(score),
                                       "bbox_xyxy_normalized": list(map(float, (x1, y1, x2, y2))),
                                       "occluded": occluded, "truncated": truncated, "inside": inside,
                                       "label_origin": "upstream_human_openimages"})
    candidates = set()
    for mid, images in sorted(by_class.items()):
        direct = accepted[mid][-1] == "direct"
        cap = args.per_class if direct else min(args.review_per_class, args.per_class)
        candidates.update(sorted(images, key=lambda x: hashlib.sha256(x.encode()).digest())[:cap])
    result = []
    with args.metadata.open(newline="") as stream:
        for row in csv.DictReader(stream):
            image = row["ImageID"]
            if image not in candidates or not row["Author"] or not row["OriginalLandingURL"]:
                continue
            license_url = row["License"]
            if not any(license_url.startswith(f"{scheme}://creativecommons.org/licenses/by/") for scheme in ("http", "https")):
                continue
            result.append({"image_id": image, "source_version": "Open Images V7 (official box download)",
                           "split": "train", "domain": "openimages_web", "author": row["Author"],
                           "author_profile": row["AuthorProfileURL"], "original_url": row["OriginalURL"],
                           "landing_url": row["OriginalLandingURL"], "source_md5": row["OriginalMD5"],
                           "license": license_url, "rotation": row["Rotation"], "boxes": annotations[image],
                           "path": f"images/{image}.jpg", "scene_group": "openimages:" + image})
    result.sort(key=lambda r: r["image_id"])
    print("Selected with provenance:", len(result), "image pool:", dict((accepted[k][0],len(v)) for k,v in by_class.items()),flush=True)
    return result


def acquire(record, directory, split="train"):
    path = directory / record["path"]
    try:
        if path.exists():
            data = path.read_bytes()
        else:
            url = f'https://open-images-dataset.s3.amazonaws.com/{split}/{record["image_id"]}.jpg'
            with urllib.request.urlopen(url, timeout=20) as response:
                data = response.read(24 * 1024 * 1024 + 1)
        if len(data) > 24 * 1024 * 1024:
            raise ValueError("file limit")
        with Image.open(io.BytesIO(data), formats=["JPEG"]) as image:
            width, height = image.size
            if width * height > 40_000_000:
                raise ValueError("pixel limit")
            image.verify()
        if not path.exists():
            scratch = path.with_suffix(".part")
            scratch.write_bytes(data)
            scratch.replace(path)
        return dict(record, width=width, height=height, sha256=hashlib.sha256(data).hexdigest(),
                    status="staged_upstream_boxes",
                    derivative="Open Images CVDF distributed JPEG; original metadata preserved")
    except (OSError, ValueError, SyntaxError) as error:
        return dict(record, status="download_error", reason=str(error))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("classes", "boxes", "metadata", "mapping", "taxonomy", "output"):
        parser.add_argument(name, type=Path)
    parser.add_argument("--per-class", type=int, default=1200)
    parser.add_argument("--workers", type=int, default=24)
    parser.add_argument("--review-per-class", type=int, default=150)
    parser.add_argument("--exclude-manifest", type=Path, action="append", default=[])
    parser.add_argument("--resume", action="store_true")
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    (args.output / "images").mkdir(exist_ok=True)
    manifest = args.output / "selection.jsonl"
    if not manifest.exists():
        records = plan(args)
        temporary = manifest.with_suffix(".part")
        temporary.write_text("".join(json.dumps(row,ensure_ascii=False)+"\n" for row in records))
        temporary.replace(manifest)
    records = list(map(json.loads,manifest.open()))
    done_path = args.output/"assets.jsonl"
    completed = set()
    counts = Counter()
    if args.resume and done_path.exists():
        with done_path.open() as previous:
            for row in map(json.loads, previous):
                if row["status"] == "staged_upstream_boxes" and (args.output/row["path"]).is_file():
                    completed.add(row["image_id"])
        counts["staged_upstream_boxes"] = len(completed)
        records = [row for row in records if row["image_id"] not in completed]
    mode = "a" if args.resume else "w"
    with ThreadPoolExecutor(args.workers) as pool, done_path.open(mode,buffering=1) as stream:
        for row in pool.map(lambda record:acquire(record,args.output), records):
            stream.write(json.dumps(row,ensure_ascii=False)+"\n")
            counts[row["status"]] += 1
            if sum(counts.values()) % 500 == 0:
                print(counts,flush=True)
    (args.output/"summary.json").write_text(json.dumps(counts,indent=2)+"\n")
