"""Build a blinded review packet stratified by source class and teacher disagreement."""
import argparse
import base64
from collections import defaultdict
import hashlib
import json
from pathlib import Path

from PIL import Image

from scripts.build_vision_review_batch import REVIEW


def build(wave, fused, output, per_stratum):
    roster = {r["id"]: r for r in map(json.loads, (wave/"reference.jsonl").open())}
    strata = defaultdict(list)
    for row in map(json.loads, fused.open()):
        source = roster[row["image_id"]]
        if source["sha256"] != row["sha256"]:
            raise ValueError(f"Evidence changed: {source['id']}")
        for box in row["box_evidence"]:
            support = (box["semantic_support"], box["localizer_max_iou"] >= .5)
            strata[box["source_id"], support].append(source)
    chosen = {}
    for key, items in sorted(strata.items(), key=lambda pair: (len(pair[1]), pair[0])):
        ordered = sorted(items, key=lambda x: hashlib.sha256(("wave-review-v1:"+x["sha256"]).encode()).digest())
        added = 0
        for row in ordered:
            if row["sha256"] not in chosen:
                chosen[row["sha256"]] = (row, key)
                added += 1
            if added >= per_stratum:
                break
    output.mkdir(parents=True, exist_ok=True)
    records, page = [], []
    for row, stratum in chosen.values():
        path = wave/row["path"]
        image = path.read_bytes()
        if hashlib.sha256(image).hexdigest() != row["sha256"]:
            raise ValueError(f"Image changed: {path}")
        with Image.open(path) as raw:
            w,h = raw.size
        boxes = []
        for box, ident in zip(row["source_boxes"], row["upstream_box_ids"], strict=True):
            x1,y1,x2,y2 = box["bbox_xyxy_normalized"]
            boxes.append({"id":ident,"ingredient_id":box["ingredient_id"],"bbox":[x1*w,y1*h,(x2-x1)*w,(y2-y1)*h]})
        record = {"id":row["id"],"sha256":row["sha256"],"width":w,"height":h,"boxes":boxes,
                  "stratum":"首波食材证据复核","path":row["path"],"sampling_stratum":stratum}
        records.append(record)
        page.append({k:v for k,v in record.items() if k != "sampling_stratum"} |
                    {"path":"data:image/jpeg;base64,"+base64.b64encode(image).decode()})
    (output/"sample.jsonl").write_text("".join(json.dumps(r,ensure_ascii=False)+"\n" for r in records))
    html=REVIEW.replace("cookwhat-human-review.jsonl","cookwhat-wave001-review.jsonl")
    (output/"wave001-review.html").write_text(html.replace("ROWS",json.dumps(page,ensure_ascii=False).replace("<","\\u003c")))
    print(f"{len(records)} images across {len(strata)} observed sampling strata")


if __name__ == "__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    for name in ("wave","fused","output"):
        parser.add_argument(name,type=Path)
    parser.add_argument("--per-stratum",type=int,default=2)
    args=parser.parse_args()
    build(args.wave,args.fused,args.output,args.per_stratum)
