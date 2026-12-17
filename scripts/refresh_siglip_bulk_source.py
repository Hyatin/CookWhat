"""Reconcile archived cohorts and unused licensed human boxes for the next bulk fit."""
from collections import Counter
import json
from pathlib import Path

from PIL import Image, ImageOps

from scripts.vision_siglip_expansion import write

ROOT = Path("data/staging/vision-100")
DEST = Path("data/staging/vision-300-agile/refreshed-source")


def merge():
    selected = {}
    counts = Counter()
    sources = ROOT / "supervisor/training-inputs"
    primary = sources / "weak-3fb1d75795df65e3/manifest.json"
    archived = [primary, *(p for p in sorted(sources.glob("weak-*/manifest.json")) if p != primary)]
    DEST.joinpath("images").mkdir(parents=True, exist_ok=True)

    def add(row, path, lane):
        sha = row["sha256"]
        prior = selected.get(sha)
        if prior is not None:
            # Keep archived split and provenance. Add no conflicting derived label.
            return
        filename = f"images/{sha}{path.suffix.lower()}"
        if not (DEST / filename).exists():
            (DEST / filename).hardlink_to(path)
        selected[sha] = {**row, "path": filename}
        counts[lane] += 1

    # Adopt all explicitly held out records before permitting any train record.
    for split in ("dev", "train"):
        for manifest in archived:
            for row in json.loads(manifest.read_text()):
                if row["split"] == split:
                    add(row, manifest.parent / row["path"], "archived")
    for lane in ("openimages-v2", "openimages-v3"):
        directory = ROOT / lane
        for line in (directory / "assets.jsonl").read_text().splitlines():
            raw = json.loads(line)
            if (raw.get("status") != "staged_upstream_boxes" or raw["sha256"] in selected
                    or raw.get("rotation") not in {"0", "0.0"}
                    or not raw.get("license", "").replace("http://", "https://", 1).startswith(
                       "https://creativecommons.org/licenses/by/")
                    or not raw.get("landing_url") or not raw.get("author")):
                continue
            width, height = raw["width"], raw["height"]
            boxes = []
            for i, annotation in enumerate(raw["boxes"]):
                if not annotation.get("ingredient_id"):
                    continue
                x, y, right, bottom = annotation["bbox_xyxy_normalized"]
                if 0 <= x < right <= 1 and 0 <= y < bottom <= 1:
                    boxes.append(dict(id=f"{raw['image_id']}:{i}", ingredient_id=annotation["ingredient_id"],
                                      bbox=[x*width, y*height, (right-x)*width, (bottom-y)*height]))
            if boxes:
                add(dict(id=raw["image_id"], sha256=raw["sha256"], size=[width, height], split="train",
                         weight=.30, grade="Bronze", group=raw.get("author_profile") or raw["author"],
                         source_url=raw["landing_url"], license=raw["license"], boxes=boxes,
                         evidence="openimages-original-human-box"), directory / raw["path"], lane)
    for lane in ("grocery", "grocery-beta"):
        directory = ROOT / lane
        for line in (directory / "assets.jsonl").read_text().splitlines():
            raw = json.loads(line)
            if (raw["sha256"] in selected or raw.get("source_split") != "train"
                    or raw.get("license") != "MIT" or not raw.get("source_group_id")
                    or not raw.get("source_asset_id", "").startswith("grocery:train/")
                    or not raw.get("license_url", "").startswith(
                        "https://github.com/marcusklasson/GroceryStoreDataset/blob/")
                    or not raw.get("ingredient_id")):
                continue
            path = directory / raw["path"]
            with Image.open(path) as image:
                width, height = ImageOps.exif_transpose(image).size
            add(dict(id=raw["source_asset_id"], sha256=raw["sha256"], size=[width, height], split="train",
                     weight=.25, grade="Bronze", group=raw["source_group_id"], source_url=raw["source_url"],
                     license=raw["license_url"], evidence="grocery-natural-training-presence",
                     boxes=[dict(id=raw["source_asset_id"], ingredient_id=raw["ingredient_id"],
                                 bbox=[0, 0, width, height])]), path, lane)
    write(DEST / "manifest.json", list(selected.values()))
    write(DEST / "summary.json", dict(unique_images=len(selected), by_source=dict(counts)))
    print(json.dumps(dict(unique_images=len(selected), by_source=counts)), flush=True)


if __name__ == "__main__":
    merge()
