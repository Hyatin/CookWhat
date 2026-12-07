"""Populate the licensed hybrid staging corpus; keep label types and domains separate."""
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import shutil

from PIL import Image


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def build(root, output):
    output.mkdir(parents=True, exist_ok=True)
    (output / "images").mkdir(exist_ok=True)
    pilot = root / "models/domain-presence/pilot-review"
    detector = root / "data/vision/fixed_detector_v2/releases/sprint01-b-reviewed"
    taxonomy = json.loads((root / "data/vision/hybrid/taxonomy-v1.json").read_text())
    class_ids = {row["ingredient_id"] for row in taxonomy["classes"]}
    records, withheld, hashes, fingerprints = [], Counter(), set(), []

    def add(path, row):
        if not path.is_file() or digest(path) != row["sha256"]:
            raise ValueError(f"Missing or modified source asset: {path}")
        with Image.open(path) as image:
            image.verify()
        with Image.open(path) as image:
            thumbnail = list(image.convert("L").resize((9, 8), Image.Resampling.LANCZOS).getdata())
        bits = sum((thumbnail[row * 9 + column] > thumbnail[row * 9 + column + 1]) << (row * 8 + column)
                   for row in range(8) for column in range(8))
        if any(split != row["split"] and (bits ^ existing).bit_count() <= 6
               for split, existing in fingerprints):
            withheld["cross_split_near_duplicate"] += 1
            return
        if row["sha256"] in hashes:
            withheld["exact_duplicate"] += 1
            return
        hashes.add(row["sha256"])
        fingerprints.append((row["split"], bits))
        name = row["sha256"] + path.suffix.lower()
        target = output / "images" / name
        if not target.exists():
            shutil.copyfile(path, target)
        records.append(dict(row, path=f"images/{name}"))

    review = {row["path"]: row for row in json.loads((detector / "manifest.json").read_text())}
    for split in ("train", "dev"):
        coco = json.loads((detector / f"instances_{split}.json").read_text())
        categories = {r["id"]: r["name"] for r in coco["categories"]}
        for image in coco["images"]:
            path = image["file_name"]
            match = review.get(path) or review.get(f"images/{split}/{Path(path).name}")
            if not match or match["decision"] != "ACCEPT" or not match["eligible_license"]:
                withheld["detector_provenance"] += 1
                continue
            boxes = [{"ingredient_id": categories[a["category_id"]], "bbox_xywh": a["bbox"]}
                     for a in coco["annotations"] if a["image_id"] == image["id"]]
            if any(b["ingredient_id"] not in class_ids for b in boxes):
                raise ValueError("Detector class outside taxonomy")
            add(detector / match["path"], {"asset_id": match["asset_id"], "sha256": match["sha256"],
                "source": match["landing_page"], "source_asset": match["source_asset_id"],
                "creator": match["creator"], "license": match["license_url"], "domain": match["domain"],
                "group": match["source_asset_id"], "split": split, "label_type": "reviewed_boxes",
                "width": image["width"], "height": image["height"], "boxes": boxes})
    for row in json.loads((pilot / "candidates.json").read_text()):
        # Author-captured store images only; product illustrations have separate provenance.
        if row["provider"] != "grocery" or row["license"] != "MIT":
            withheld["other_source_pending"] += 1
            continue
        if row["source_split"] != "train":
            withheld["original_store_nontrain"] += 1
            continue
        labels = ["culinary_leek" if key == "leek" else key for key in row["source_labels"]]
        if not set(labels) <= class_ids:
            withheld["outside_taxonomy"] += 1
            continue
        add(pilot / row["path"], {"asset_id": row["asset"], "source": row["source"], "source_asset": row["asset"],
            "sha256": row["sha256"], "license": row["license_url"], "creator": row["creator"], "domain": "grocery",
            "source_scene_proxy": row["scene"], "group": "grocery:" + row["source_label_raw"],
            "split": "train", "label_type": "upstream_presence_only", "labels": labels})
    diagnostics = root / "models/domain-presence/pilot-return/kitchen-public"
    for row in json.loads((diagnostics / "source.json").read_text()):
        if not row["license"].startswith(("https://creativecommons.org/licenses/by/",
                                         "https://creativecommons.org/licenses/by-sa/")):
            withheld["kitchen_license_pending"] += 1
            continue
        add(diagnostics / row["path"], {"asset_id": row["source"], "source": row["source"],
            "source_asset": row["original_url"], "group": row["creator"], "sha256": row["sha256"],
            "creator": row["creator"], "license": row["license"], "domain": "public_kitchen",
            "split": "diagnostic", "label_type": "unscored_diagnostic"})
    groups = {}
    for row in records:
        prior = groups.setdefault(row["group"], row["split"])
        if prior != row["split"]:
            raise ValueError(f'Split group leak: {row["group"]}')
    (output / "manifest.jsonl").write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in records))
    summary = {"assets": len(records), "counts": dict(Counter(f"{r['label_type']}:{r['split']}" for r in records)),
               "withheld": withheld, "real_kitchen_independent_test": "missing", "training_gate": "blocked"}
    (output / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")
    print(summary)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--root", type=Path, default=Path.cwd())
    args = parser.parse_args()
    build(args.root, args.output)
