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


def report(targets, root, hybrid, prior, profiles=None):
    scope={r["ingredient_id"]:r for r in json.loads(targets.read_text())["targets"]}
    mapped=defaultdict(set)
    if profiles is not None:
        for source, mapping in profiles.items():
            if source == "openimages_v7":
                for dataset, entries in mapping.items():
                    if dataset not in {"openimages_v7", "lvis_v1"}:
                        continue
                    for label, _ in entries.values():
                        mapped[label].add(dataset)
            else:
                for label in (mapping.values() if source == "grocery_store" else mapping):
                    mapped[label].add(source)
    asset_classes=defaultdict(set)
    sources=Counter()
    for name,file in [
        ("openimages_existing",hybrid/"training/provisional-split.jsonl"),
        ("openimages_new",root/"openimages-v2/assets.jsonl"),
        ("openimages_presence",root/"oi-presence/assets.jsonl"),
        ("openimages_presence_next",root/"oi-presence-next/assets.jsonl"),
        ("openimages_presence_tail",root/"oi-presence-tail/assets.jsonl"),
        ("openimages_presence_alias",root/"oi-presence-alias/assets.jsonl"),
        ("openimages_presence_repair_tail",root/"oi-presence-repair-tail/assets.jsonl"),
        ("openimages_presence_agile01",root/"oi-presence-agile01/assets.jsonl"),
        ("openimages_presence_agile_wide01",root/"oi-presence-agile-wide01/assets.jsonl"),
        ("openimages_third",root/"openimages-v3/assets.jsonl"),
        ("grocery_existing_1",prior/"acquisition-gap-v1/assets-audited.jsonl"),
        ("grocery_existing_2",prior/"acquisition-gap-v2/assets.jsonl"),
        ("grocery_existing_3",prior/"acquisition-gap-v3/assets.jsonl"),
        ("grocery_new",root/"grocery/assets.jsonl"),
        ("grocery_beta",root/"grocery-beta/assets.jsonl"),
        ("commons_new",root/"commons/assets.jsonl"),
        ("commons_search_new",root/"commons-v2/assets.jsonl"),
        ("commons_deficit",root/"deficits-v1/assets.jsonl"),
        ("commons_beta_expanded",root/"deficits-beta-expanded/assets.jsonl"),
        ("commons_supervisor",root/"deficits-supervised/assets.jsonl"),
        *((path.parent.name, path) for pattern in ("deficits-bulk-*/assets.jsonl",
                                                   "deficits-cycle-*/assets.jsonl")
          for path in sorted(root.glob(pattern))),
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
    beta_boxes=defaultdict(Counter)
    fixture=root/"beta-fixture-v1/manifest.json"
    if fixture.exists():
        for row in json.loads(fixture.read_text()):
            for box in row["boxes"]:
                beta_boxes[box["ingredient_id"]][row["grade"]+"_"+row["split"]] += 1
    experiments=defaultdict(dict)
    result_files = [*(root/"detector-results").glob("*/dev.json"),
                    *(root/"beta-production/results").glob("*/dev.json")]
    for result in sorted(result_files):
        config=json.loads((result.parent/"experiment.json").read_text())
        output=json.loads(result.read_text())
        for label, index in config["classes"].items():
            evaluated=[r for r in output if index in r["target_classes"]]
            experiments[label][result.parent.name]={
                "status":"experimental_checkpoint_evaluated",
                "dev_images_with_verified_identity":len(evaluated),
                "dev_identity_hits_at_10":sum(index in r["labels"] for r in evaluated)}
    context_hashes={r["sha256"] for r in rows(root/"nutrition5k-context/assets.jsonl")}
    return {"target_count":len(scope),"targets_with_configured_sources":sum(bool(mapped[k]) for k in scope),"unique_candidate_ingredient_images":len(asset_classes),
            "candidate_images_containing_target":sum(bool(v & scope.keys()) for v in asset_classes.values()),
            "unique_prepared_context_images":len(context_hashes-asset_classes.keys()),
            "new_unique_candidate_images":sum(sources.values())-sum(
                sources[name] for name in ("openimages_existing","grocery_existing_1",
                                           "grocery_existing_2","grocery_existing_3")),
            "counts_by_first_manifest":sources,
            "classes_with_any_source_proposal":len(coverage),
            "classes_without_source_proposals":sorted(scope.keys()-coverage.keys()),
            "classes_with_verified_train_boxes":sum(any(k.endswith("_train") for k in m) for m in allowed_box.values()),
            "classes_with_verified_dev_boxes":sum(any(k.endswith("_dev") for k in m) for m in allowed_box.values()),
            "first_generation_trained_and_inferable_classes":0,
            "per_target":[{**r,"source_candidate_images":coverage[key],"existing_box_image_incidence":old_counts[key],
                            "verified_box_counts":allowed_box[key], "configured_source_routes":sorted(mapped[key]),
                            "beta_fixture_boxes":beta_boxes[key], "model_experiments":experiments[key]} for key,r in scope.items()]}


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    for key in ("targets","root","hybrid","prior"):
        p.add_argument(key,type=Path)
    p.add_argument("--profiles",type=Path)
    a=p.parse_args()
    print(json.dumps(report(a.targets,a.root,a.hybrid,a.prior,json.loads(a.profiles.read_text()) if a.profiles else None),ensure_ascii=False,indent=2))
