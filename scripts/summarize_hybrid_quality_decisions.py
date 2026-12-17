"""Reconcile visual decisions and report eligibility by class and isolated split."""
import argparse
from collections import Counter, defaultdict
import json
from pathlib import Path


def rows(path):
    with path.open() as stream:
        return list(map(json.loads, stream))


def summarize(coco, manifest, decisions, output):
    images = {image["source_id"]: image for image in coco["images"]}
    names = {category["id"]: category["name"] for category in coco["categories"]}
    labels = defaultdict(Counter)
    for box in coco["annotations"]:
        labels[box["image_id"]][names[box["category_id"]]] += 1
    splits = {row["image_id"]: row for row in manifest}
    if set(splits) != set(images):
        raise ValueError("Split manifest does not describe the complete evidence corpus")
    groups, digests = {}, {}
    decisions_by_id = {}
    counts = Counter()
    coverage = {name: {"train": Counter(), "dev": Counter()} for name in sorted(names.values())}
    for decision in decisions:
        key = decision["image_id"]
        if key in decisions_by_id or images[key]["sha256"] != decision["sha256"]:
            raise ValueError(f"{key}: duplicate decision or wrong image hash")
        decisions_by_id[key] = decision
    with output.open("w") as stream:
        for key, image in images.items():
            item = splits[key]
            split = item["provisional_split"]
            if item["sha256"] != image["sha256"]:
                raise ValueError(f"{key}: split digest mismatch")
            if groups.setdefault(item["group"], split) != split or digests.setdefault(item["sha256"], split) != split:
                raise ValueError(f"{key}: group or exact duplicate crosses splits")
            decision = decisions_by_id.get(key, {})
            status = decision.get("status", "unreviewed")
            counts[status] += 1
            if decision.get("formal_training_approval"):
                raise ValueError("Formal approval requires the reviewed dataset ingestion workflow")
            for name, count in labels[image["id"]].items():
                coverage[name][split]["candidates"] += 1
                if status == "review_pass":
                    coverage[name][split]["visual_precheck_images"] += 1
                    coverage[name][split]["visual_precheck_boxes"] += count
                coverage[name][split]["formally_approved_images"] += 0
            stream.write(json.dumps({"image_id": key, "sha256": image["sha256"], "group": item["group"],
                                     "provisional_split": split, "status": status, "decision": decision or None,
                                     "eligible_for_train": False}, ensure_ascii=False) + "\n")
    return {"decisions": counts, "class_split_counts": coverage, "eligible_training_classes": [],
            "approved_images": 0, "approved_boxes": 0, "hard_pass": False}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("coco", "split", "output"):
        parser.add_argument(name, type=Path)
    parser.add_argument("decisions", type=Path, nargs="+")
    args = parser.parse_args()
    print(json.dumps(summarize(json.loads(args.coco.read_text()), rows(args.split),
                              [row for path in args.decisions for row in rows(path)], args.output),
                     ensure_ascii=False, indent=2))
