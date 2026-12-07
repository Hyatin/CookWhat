"""Prioritize human review of upstream boxes using full FP32 model evidence."""
import argparse
from collections import Counter, defaultdict
import json
from pathlib import Path

from scripts.audit_full_hybrid_evidence import audit
from scripts.tier_hybrid_review import records

PHRASES = {"cucumber": "黄瓜", "pineapple": "凤梨"}
CONTEXT = {"prepared meal", "illustration", "food packaging"}


def iou(a, b):
    x, y, w, h = a
    x1, y1, x2, y2 = b
    overlap = max(0, min(x + w, x2) - max(x, x1)) * max(0, min(y + h, y2) - max(y, y1))
    union = w * h + max(0, x2 - x1) * max(0, y2 - y1) - overlap
    return overlap / union if union > 0 else 0


def triage(coco, evidence, output):
    result = audit(coco, evidence)
    images = {image["source_id"]: image for image in coco["images"]}
    boxes = defaultdict(list)
    for box in coco["annotations"]:
        boxes[box["image_id"]].append(box)
    classes = {c["name"] for c in coco["categories"]}
    box_classes = {c["id"]: c["name"] for c in coco["categories"]}
    flags = Counter()
    seen = set()
    with output.open("w") as stream:
        for row in records(evidence):
            key = row["image_id"]
            seen.add(key)
            image = images[key]
            upstream = boxes[image["id"]]
            issues = defaultdict(list)
            for candidate in row["dino_candidates"]:
                phrase = candidate["phrase"].strip().casefold()
                mapped = PHRASES.get(phrase, phrase.replace(" ", "_"))
                if phrase in CONTEXT:
                    issues["possible_wrong_scene_or_state"].append(candidate)
                if mapped in classes and not any(
                    box_classes[b["category_id"]] == mapped and iou(b["bbox"], candidate["bbox_xyxy"]) >= .35
                    for b in upstream
                ):
                    issues["possible_omitted_or_misclassified_box"].append(candidate)
            for box in row["upstream_box_evidence"]:
                if box["canonical_id"] == "cabbage":
                    issues["cabbage_subtype_mapping_required"].append(box["upstream_box_id"])
                if box["sam_score"] < .75:
                    issues["possible_box_geometry_or_segmentation_issue"].append(box["upstream_box_id"])
                if any(c["id"] != box["canonical_id"] and c["tier"] == "high" for c in box["siglip_candidates"]):
                    issues["possible_crop_class_conflict"].append(box["upstream_box_id"])
            flags.update(issues.keys())
            stream.write(json.dumps({"image_id": key, "sha256": row["image_sha256"],
                                     "status": "needs_visual_verification", "issues": dict(issues),
                                     "eligible_for_train": False}, ensure_ascii=False) + "\n")
        for key in sorted(images.keys() - seen):
            stream.write(json.dumps({"image_id": key, "sha256": images[key]["sha256"],
                                     "status": "awaiting_full_model_review", "eligible_for_train": False}) + "\n")
    return {**result, "image_flags": flags}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("coco", "evidence", "output"):
        parser.add_argument(name, type=Path)
    args = parser.parse_args()
    print(json.dumps(triage(json.loads(args.coco.read_text()), args.evidence, args.output),
                     ensure_ascii=False, indent=2))
