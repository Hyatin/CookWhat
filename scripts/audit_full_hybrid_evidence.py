"""Reconcile full review evidence with COCO inputs without approving training labels."""
import argparse
from collections import Counter, defaultdict
import json
from pathlib import Path

from scripts.tier_hybrid_review import records


def audit(coco, evidence):
    images = {image["source_id"]: image for image in coco["images"]}
    names = {category["id"]: category["name"] for category in coco["categories"]}
    boxes = defaultdict(dict)
    for box in coco["annotations"]:
        boxes[box["image_id"]][box["id"]] = names[box["category_id"]]
    reviewed = set()
    coverage = Counter()
    artifact = None
    box_count = 0
    for row in records(evidence):
        key = row["image_id"]
        image = images[key]
        if (key in reviewed or image["sha256"] != row["image_sha256"]
                or row["eligible_for_train"] is not False
                or row["eligible_for_test"] is not False or row.get("escalations") is not None
                or row.get("precision", "fp32") != "fp32"):
            raise ValueError(f"{key}: evidence is not a unique full FP32 review row")
        if artifact is None:
            artifact = row["artifacts"]
        if row["artifacts"] != artifact or not isinstance(row["dino_candidates"], list):
            raise ValueError(f"{key}: inconsistent model provenance or DINO output")
        items = row["upstream_box_evidence"]
        actual = {box["upstream_box_id"]: box["canonical_id"] for box in items}
        if (actual != boxes[image["id"]] or len(actual) != len(items)
                or any(not box["mask_rle"]["counts"] or len(box["mask_rle"]["size"]) != 2
                       or not isinstance(box["siglip_candidates"], list) for box in items)):
            raise ValueError(f"{key}: incomplete SAM or SigLIP evidence")
        reviewed.add(key)
        coverage.update(set(actual.values()))
        box_count += len(items)
    return {"input_images": len(images), "reviewed_images": len(reviewed),
            "remaining_images": len(images) - len(reviewed), "reviewed_boxes": box_count,
            "class_image_counts": coverage, "artifact_identity": artifact,
            "full_model_evidence_complete": bool(images) and len(reviewed) == len(images),
            "training_approval_inferred": False}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("coco", type=Path)
    parser.add_argument("evidence", type=Path)
    args = parser.parse_args()
    print(json.dumps(audit(json.loads(args.coco.read_text()), args.evidence), ensure_ascii=False, indent=2))
