"""Assemble a reviewable detection corpus without labelling unreviewed web images as test truth."""
import argparse
from collections import Counter
import json
import os
from pathlib import Path


def load(path):
    with path.open() as stream:
        return list(map(json.loads,stream))


def assemble(args):
    candidates = load(args.oid/"assets.jsonl")
    frozen = json.loads(args.frozen.read_text())
    forbidden = {r["provenance"]["source_asset_id"] for r in frozen
                 if r.get("published_path") and "/images/dev/" in r["published_path"]
                 and r.get("provenance",{}).get("source_asset_id")}
    bad = {row["image_id"]:row["reason"] for row in json.loads(args.visual_review.read_text())}
    args.output.mkdir(parents=True,exist_ok=True)
    (args.output/"train_review").mkdir(exist_ok=True)
    kept, seen, totals = [], set(), Counter()
    with (args.output/"review-queue.jsonl").open("w") as stream:
        for record in candidates:
            iid = record["image_id"]
            if record["status"] != "staged_upstream_boxes":
                totals["download_error"] += 1
                continue
            if iid in forbidden:
                totals["locked_dev_image"] += 1
                continue
            if record["sha256"] in seen:
                totals["exact_same_bytes"] += 1
                continue
            seen.add(record["sha256"])
            if iid in bad:
                totals["manual_reject"] += 1
                stream.write(json.dumps({"image_id":iid,"status":"manual_reject","reason":bad[iid]})+"\n")
                continue
            boxes = [b for b in record["boxes"] if b["mapping"] == "direct"]
            if not boxes:
                totals["no_direct_id_mapping"] += 1
                continue
            area = max((b["bbox_xyxy_normalized"][2]-b["bbox_xyxy_normalized"][0]) *
                       (b["bbox_xyxy_normalized"][3]-b["bbox_xyxy_normalized"][1]) for b in boxes)
            priority = "high" if area < .06 or len(record["boxes"]) != len(boxes) or any(
                b["occluded"] == "1" or b["truncated"] == "1" for b in boxes) else "standard"
            kept.append((record,boxes))
            stream.write(json.dumps({"image_id":iid,"status":"review_required","priority":priority,
                                     "reasons":["raw_state_and_instance_exhaustiveness_check"],
                                     "labels":sorted({b["ingredient_id"] for b in boxes})},ensure_ascii=False)+"\n")
            totals["provisional_detection_candidate"] += 1
    keys = sorted({b["ingredient_id"] for _, boxes in kept for b in boxes})
    categories = [{"id":i,"name":key} for i,key in enumerate(keys,1)]
    by_class = {c["name"]:c["id"] for c in categories}
    images, boxes = [], []
    coverage = Counter()
    for i,(r,upstream_boxes) in enumerate(kept,1):
        src = args.oid/r["path"]
        dest = args.output/"train_review"/src.name
        if not dest.exists():
            os.link(src,dest)
        images.append({"id":i,"file_name":dest.name,"width":r["width"],"height":r["height"],
                       "source_id":r["image_id"],"sha256":r["sha256"]})
        coverage.update({b["ingredient_id"] for b in upstream_boxes})
        for box in upstream_boxes:
            x1,y1,x2,y2 = box["bbox_xyxy_normalized"]
            w,h = r["width"],r["height"]
            bounds = [x1*w,y1*h,(x2-x1)*w,(y2-y1)*h]
            boxes.append({"id":len(boxes)+1,"image_id":i,"category_id":by_class[box["ingredient_id"]],
                          "bbox":bounds,"area":bounds[2]*bounds[3],"iscrowd":0,
                          "label_origin":"upstream_human_openimages","raw_state_reviewed":False})
    output = {"info":{"status":"train_review_only","limitations":"Upstream boxes are not guaranteed exhaustive."},
              "images":images,"categories":categories,"annotations":boxes}
    (args.output/"train_review"/"_annotations.coco.json").write_text(json.dumps(output,ensure_ascii=False)+"\n")
    report = {"hard_pass":False,"explicit_training_approval":False,"counts":totals,
              "box_count":len(boxes),"class_image_counts":coverage,
              "blocking":["raw state and exhaustive labels have not passed review",
                          "reviewed group-separated training and development splits are unavailable"]}
    (args.output/"training-gate.json").write_text(json.dumps(report,ensure_ascii=False,indent=2)+"\n")
    print(report)


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    for name in ("oid","frozen","visual_review","output"):
        parser.add_argument(name,type=Path)
    assemble(parser.parse_args())
