"""Verify a consented, human-boxed kitchen holdout against training provenance."""
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path

REQUIRED_SCENES = {"single", "multiple", "fridge", "packaged", "occluded", "prepared", "negative"}


def rows(path):
    with path.open() as stream:
        return list(map(json.loads,stream))


def evaluate(args):
    recipes = json.loads(args.taxonomy.read_text())
    known = {r["ingredient_id"] for r in recipes["classes"]}
    reference = [r for manifest in [*args.train, *args.exclude] for r in rows(manifest)]
    upstream_digests = {r.get("sha256") for r in reference}
    upstream_scenes = {r.get("scene_group") or r.get("source_group") for r in reference}
    upstream_assets = {str(r.get("source_url") or r.get("original_url") or r.get("image_id")) for r in reference}
    failure = Counter()
    seen, seen_sha, seen_assets = set(), set(), set()
    scenes = Counter()
    photographers = set()
    accepted = []
    for row in rows(args.holdout):
        scenes_for_image = set(row.get("scene_types", [])) & REQUIRED_SCENES
        required = ("path","sha256","source_asset","scene_group","creator","rights_evidence","labels_verified_by")
        if not all(row.get(item) for item in required) or row.get("license_for_evaluation") is not True:
            failure["missing_rights_or_review"] += 1
            continue
        if row.get("domain") != "cookwhat_kitchen" or row.get("synthetic") or row.get("split") != args.split:
            failure["ineligible_domain_or_split"] += 1
            continue
        if row["sha256"] in upstream_digests or row["scene_group"] in upstream_scenes or str(row["source_asset"]) in upstream_assets:
            failure["train_test_overlap"] += 1
            continue
        if row["scene_group"] in seen or row["sha256"] in seen_sha or row["source_asset"] in seen_assets:
            failure["duplicate_scene_image_or_asset"] += 1
            continue
        file=(args.holdout.parent/row["path"]).resolve()
        if not file.is_relative_to(args.holdout.parent.resolve()) or not file.is_file():
            failure["missing_image"] += 1
            continue
        with file.open("rb") as stream:
            if hashlib.file_digest(stream,"sha256").hexdigest()!=row["sha256"]:
                failure["image_sha_mismatch"] += 1
                continue
        boxes=row.get("boxes",[])
        if boxes and "negative" in scenes_for_image or not boxes and "negative" not in scenes_for_image:
            failure["negative_inconsistent"] += 1
            continue
        if any(not valid_box(b,known,row) for b in boxes):
            failure["model_only_or_invalid_bbox"] += 1
            continue
        if "multiple" in scenes_for_image and len({b["ingredient_id"] for b in boxes}) < 2:
            failure["multiple_scene_has_fewer_than_two_classes"] += 1
            continue
        seen.add(row["scene_group"])
        seen_sha.add(row["sha256"])
        seen_assets.add(row["source_asset"])
        photographers.add(row["creator"])
        scenes.update(scenes_for_image)
        accepted.append(row)
    minimum = 300 if args.split == "test" else 30
    result = {"split":args.split,"accepted":len(accepted),"minimum":minimum,"creators":len(photographers),
              "coverage":scenes,"failures":failure,"missing_scenes": sorted(REQUIRED_SCENES-scenes.keys()),
              "hard_pass":len(accepted)>=minimum and not failed_scenes(scenes) and not failure}
    args.output.write_text(json.dumps(result,ensure_ascii=False,indent=2)+"\n")
    print(result)


def failed_scenes(scenes):
    return REQUIRED_SCENES - scenes.keys()


def valid_box(box,known,row):
    if (box.get("label_origin")!="human_verified" or box.get("annotation_kind")!="object_bbox"
            or box.get("ingredient_id") not in known):
        return False
    bounds=box.get("bbox_xywh",[])
    if len(bounds)!=4 or not all(isinstance(v,(int,float)) for v in bounds):
        return False
    x,y,w,h=bounds
    width,height=row.get("width",0),row.get("height",0)
    if not (0<=x<x+w<=width and 0<=y<y+h<=height):
        return False
    return w*h<.95*width*height or box.get("tight_bbox_confirmed") is True


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("taxonomy",type=Path)
    parser.add_argument("holdout",type=Path)
    parser.add_argument("output",type=Path)
    parser.add_argument("--train",type=Path,action="append",default=[])
    parser.add_argument("--split", choices=("diagnostic", "test"), default="test")
    parser.add_argument("--exclude", type=Path, action="append", default=[],
                        help="Manifest of another evaluation split that must stay isolated")
    evaluate(parser.parse_args())
