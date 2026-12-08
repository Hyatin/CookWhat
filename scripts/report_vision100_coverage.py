"""Count unique raw sources and supervision separately for the 100-class target."""
import argparse
from collections import Counter, defaultdict
import json
from pathlib import Path


def rows(path):
    if not path.exists():
        return
    with path.open() as stream:
        for line in stream:
            if not line.endswith("\n"):
                break
            yield json.loads(line)


def report(targets, root, hybrid, prior):
    scope={r["ingredient_id"]:r for r in json.loads(targets.read_text())["targets"]}
    asset_classes=defaultdict(set)
    sources=Counter()
    for name,file in [
        ("openimages_existing",hybrid/"training/provisional-split.jsonl"),
        ("openimages_new",root/"openimages-v2/assets.jsonl"),
        ("grocery_existing_1",prior/"acquisition-gap-v1/assets-audited.jsonl"),
        ("grocery_existing_2",prior/"acquisition-gap-v2/assets.jsonl"),
        ("grocery_existing_3",prior/"acquisition-gap-v3/assets.jsonl"),
        ("grocery_new",root/"grocery/assets.jsonl"),
        ("commons_new",root/"commons/assets.jsonl"),
    ]:
        for row in rows(file):
            if not row.get("sha256") or row.get("status")=="download_error" or row.get("quality_grade")=="Rejected":
                continue
            digest=row["sha256"]
            if digest not in asset_classes:
                sources[name]+=1
            label=row.get("ingredient_id") or row.get("ingredient_hint")
            if label:
                asset_classes[digest].add(label)
            asset_classes[digest].update(b["ingredient_id"] for b in row.get("boxes",()))
    old_counts=Counter()
    for row in rows(root/"existing-teacher-lanes.jsonl"):
        asset_classes[row["sha256"]].update(x["ingredient_id"] for x in row["proposals"])
        old_counts.update({x["ingredient_id"] for x in row["proposals"]})
    coverage=Counter()
    for names in asset_classes.values():
        coverage.update(names & scope.keys())
    allowed_box=defaultdict(Counter)
    for row in rows(root/"existing-teacher-lanes.jsonl"):
        for box in row["reviewed_positive_boxes"]:
            allowed_box[box["ingredient_id"]][row["supervision"]+"_"+row["split"]] += 1
    context_hashes={r["sha256"] for r in rows(root/"nutrition5k-context/assets.jsonl")}
    return {"target_count":len(scope),"unique_candidate_ingredient_images":len(asset_classes),
            "candidate_images_containing_target":sum(bool(v & scope.keys()) for v in asset_classes.values()),
            "unique_prepared_context_images":len(context_hashes-asset_classes.keys()),
            "new_unique_candidate_images":sources["openimages_new"]+sources["grocery_new"]+sources["commons_new"],
            "counts_by_first_manifest":sources,
            "classes_with_any_source_proposal":len(coverage),
            "classes_without_source_proposals":sorted(scope.keys()-coverage.keys()),
            "classes_with_verified_train_boxes":sum(any(k.endswith("_train") for k in m) for m in allowed_box.values()),
            "classes_with_verified_dev_boxes":sum(any(k.endswith("_dev") for k in m) for m in allowed_box.values()),
            "first_generation_trained_and_inferable_classes":0,
            "per_target":[{**r,"source_candidate_images":coverage[key],"existing_box_image_incidence":old_counts[key],
                            "verified_box_counts":allowed_box[key]} for key,r in scope.items()]}


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    for key in ("targets","root","hybrid","prior"):
        p.add_argument(key,type=Path)
    a=p.parse_args()
    print(json.dumps(report(a.targets,a.root,a.hybrid,a.prior),ensure_ascii=False,indent=2))
