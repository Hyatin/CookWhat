"""Audit upstream provenance and COCO geometry before ingredient-state review."""
import argparse
from collections import Counter, defaultdict
import json
from pathlib import Path


def audit(coco_path, assets_path, output):
    coco = json.loads(coco_path.read_text())
    with assets_path.open() as stream:
        assets = {row["image_id"]: row for row in map(json.loads, stream)}
    categories = {row["id"]: row["name"] for row in coco["categories"]}
    boxes = defaultdict(list)
    for box in coco["annotations"]:
        boxes[box["image_id"]].append(box)
    outcomes = Counter()
    coverage = Counter()
    valid_boxes = 0
    sources = set()
    with output.open("w") as stream:
        for image in coco["images"]:
            source = assets[image["source_id"]]
            reasons = []
            if not all(source.get(key) for key in ("author", "original_url", "scene_group", "source_version")):
                reasons.append("incomplete_provenance")
            if source.get("license") != "https://creativecommons.org/licenses/by/2.0/":
                reasons.append("license_not_approved_for_this_source")
            if image["sha256"] != source.get("sha256") or image["sha256"] in sources:
                reasons.append("manifest_sha_mismatch_or_duplicate")
            sources.add(image["sha256"])
            labels = set()
            for box in boxes[image["id"]]:
                x, y, w, h = box["bbox"]
                if not (0 <= x < x + w <= image["width"] + 1e-6 and 0 <= y < y + h <= image["height"] + 1e-6):
                    reasons.append("invalid_box_geometry")
                if box["category_id"] not in categories or box.get("label_origin") != "upstream_human_openimages":
                    reasons.append("invalid_class_or_box_origin")
                labels.add(categories.get(box["category_id"]))
            if not labels:
                reasons.append("empty_box_list")
            if reasons:
                outcomes.update(set(reasons))
            else:
                outcomes["metadata_and_geometry_pass"] += 1
                valid_boxes += len(boxes[image["id"]])
                coverage.update(labels)
            stream.write(json.dumps({"image_id": image["source_id"], "sha256": image["sha256"],
                                     "class_ids": sorted(labels - {None}), "hard_issues": sorted(set(reasons)),
                                     "review_required": ["ingredient_state", "box_tightness", "omitted_instances"],
                                     "eligible_for_train": False}, ensure_ascii=False) + "\n")
    return {"outcomes": outcomes, "boxes_geometry_checked": valid_boxes,
            "class_image_counts_metadata_and_geometry_pass": coverage}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("coco", "assets", "output"):
        parser.add_argument(name, type=Path)
    args = parser.parse_args()
    print(json.dumps(audit(args.coco, args.assets, args.output), ensure_ascii=False, indent=2))
