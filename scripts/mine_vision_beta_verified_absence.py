"""Join verified, class-specific Open Images absences to frozen training images."""
import argparse
from collections import Counter, defaultdict
import csv
import hashlib
import json
from pathlib import Path


def build(labels, class_names, source_map, fixture, output):
    mapping=json.loads(source_map.read_text())["openimages_v7"]["openimages_v7"]
    with class_names.open() as stream:
        canonical={mid:mapping[name][0] for mid,name in csv.reader(stream)
                   if name in mapping and mapping[name][1]=="direct"}
    images=json.loads(fixture.read_text())
    vocabulary={box["ingredient_id"] for row in images if row["split"]=="train" for box in row["boxes"]}
    boxes={r["id"]:{b["ingredient_id"] for b in r["boxes"]} for r in images if r["split"]=="train"}
    candidates=defaultdict(set)
    positives=defaultdict(set)
    with labels.open() as stream:
        header=next(stream)
        if next(csv.reader([header]))!=["ImageID","Source","LabelName","Confidence"]:
            raise ValueError("Unexpected Open Images verified label schema")
        for line in stream:
            key=line.partition(",")[0]
            if key not in boxes:
                continue
            _, provenance, mid, confidence=next(csv.reader([line]))
            if mid not in canonical or canonical[mid] not in vocabulary:
                continue
            if provenance not in {"verification","crowdsource-verification"}:
                continue
            label=canonical[mid]
            value=float(confidence)
            if value==0:
                candidates[key].add(label)
            elif value==1:
                positives[key].add(label)
    annotation_hash=None
    with labels.open("rb") as stream:
        annotation_hash=hashlib.file_digest(stream,"sha256").hexdigest()
    stats=Counter()
    for row in images:
        key=row["id"]
        if row["split"]=="train" and key in candidates:
            absent=candidates[key]-positives[key]-boxes[key]
            if absent:
                row["verified_absent"]=sorted(absent)
                row["absence_review_evidence"]={"dataset":"Open Images V7","source":"human_verified_image_labels",
                                                "annotation_sha256":annotation_hash,"image_id":key}
                stats.update(absent)
    output.write_text(json.dumps(images,ensure_ascii=False,indent=2))
    print(json.dumps({"per_class_absences":stats,"images_with_absence":sum("verified_absent" in r for r in images),
                      "annotation_sha256":annotation_hash},ensure_ascii=False))


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    for name in ("labels","class_names","source_map","fixture","output"):
        parser.add_argument(name,type=Path)
    args=parser.parse_args()
    build(args.labels,args.class_names,args.source_map,args.fixture,args.output)
