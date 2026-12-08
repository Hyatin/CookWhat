"""Reconcile retained full teacher evidence and separate weak and trainable targets."""
import argparse
from collections import Counter, defaultdict
import json
from pathlib import Path

from scripts.tier_hybrid_review import records
from scripts.triage_full_hybrid_evidence import iou


def load(path):
    with path.open() as stream:
        return list(map(json.loads,stream))


def build(args):
    targets={r["ingredient_id"] for r in json.loads(args.targets.read_text())["targets"]}
    coco=json.loads(args.coco.read_text())
    images={r["source_id"]:r for r in coco["images"]}
    names={r["id"]:r["name"] for r in coco["categories"]}
    boxes=defaultdict(dict)
    for r in coco["annotations"]:
        boxes[r["image_id"]][r["id"]]=r
    split={r["image_id"]:r for r in load(args.split)}
    reviews={}
    for path in (args.gold,args.silver):
        for r in load(path):
            key=r.get("image_id") or r["id"]
            if key in reviews:
                raise ValueError(f"{key}: colliding approval")
            reviews[key]=r
    audit={r["id"] for r in load(args.audit)}
    if audit & reviews.keys():
        raise ValueError("Calibration asset entered supervision")
    counts=Counter()
    coverage=defaultdict(Counter)
    seen=set()
    with args.output.open("w") as out:
        for record in records(args.evidence):
            key=record["image_id"]
            image=images[key]
            if key in seen or image["sha256"]!=record["image_sha256"]:
                raise ValueError(f"{key}: original identity mismatch")
            seen.add(key)
            upstream=boxes[image["id"]]
            expected=reviews.get(key)
            if expected and expected["sha256"]!=image["sha256"]:
                raise ValueError(f"{key}: approved image changed")
            support=[]
            for item in record["upstream_box_evidence"]:
                box=upstream[item["upstream_box_id"]]
                label=names[box["category_id"]]
                if label not in targets:
                    continue
                phrase={"黄瓜":"cucumber","凤梨":"pineapple"}.get(label,label.replace("_"," "))
                agreeing=[iou(box["bbox"],det["bbox_xyxy"]) for det in record["dino_candidates"]
                          if det["phrase"]==phrase]
                crop_agrees=any(p["id"]==label and p["tier"]=="high" for p in item["siglip_candidates"])
                coverage[label]["source_box_proposals"]+=1
                support.append({"upstream_box_id":box["id"],"ingredient_id":label,"bbox":box["bbox"],
                                "dino_max_iou":max(agreeing,default=None),"siglip_high_agrees":crop_agrees,
                                "sam_score":item["sam_score"]})
            confirmed=[]
            if expected:
                confirmed=[b for b in expected["boxes"] if b["ingredient_id"] in targets]
                for b in confirmed:
                    coverage[b["ingredient_id"]][expected["grade"]+"_boxes"]+=1
            if confirmed:
                counts[expected["grade"]+"_images"]+=1
            elif support:
                counts["unapproved_proposal_images"]+=1
            counts["proposals"]+=len(support)
            row={"image_id":key,"sha256":image["sha256"],"original_teacher_artifacts":record["artifacts"],
                 "split":split[key]["provisional_split"],
                 "group":split[key]["group"],"calibration_only":key in audit,
                 "proposals":support,"reviewed_positive_boxes":confirmed,
                 "supervision":expected["grade"] if confirmed else "unapproved",
                 "unknown_regions":"ignore"}
            out.write(json.dumps(row,ensure_ascii=False)+"\n")
    if len(seen)!=len(images):
        raise ValueError("Expected complete original evidence, found missing image IDs")
    print(json.dumps({"input_images":len(seen),"target_classes":len(targets),"counts":counts,
                      "coverage":dict(sorted(coverage.items()))},ensure_ascii=False,indent=2))


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    for name in ("targets","coco","evidence","split","gold","silver","audit","output"):
        parser.add_argument(name,type=Path)
    build(parser.parse_args())
