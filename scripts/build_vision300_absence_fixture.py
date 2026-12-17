"""Add explicit Open Images class negatives to the latest student cohort."""
from collections import Counter, defaultdict
import csv
import hashlib
import json
import os
from pathlib import Path
import re


def build(root, base, targets, output):
    cohort=json.loads(base.read_text())
    ids={r["id"].removeprefix("openimages-v7:"):r for r in cohort
         if r["split"]=="train" and re.fullmatch(r"[a-f0-9]{16}",r["id"].removeprefix("openimages-v7:"))}
    trained={b["ingredient_id"] for r in cohort if r["split"]=="train" for b in r["boxes"]}
    grouped=defaultdict(list)
    for row in json.loads(targets.read_text())["targets"]:
        grouped[row["labels"]["en"].casefold()].append(row["ingredient_id"])
    names={label:ids[0] for label,ids in grouped.items() if len(ids)==1 and ids[0] in trained}
    with (root/"oi-v7-class-descriptions.csv").open() as stream:
        classes={mid:names[label.casefold()] for mid,label in csv.reader(stream) if label.casefold() in names}
    negatives=defaultdict(set)
    positives=defaultdict(set)
    labels=root/"beta-production/oidv7-human-labels.csv"
    with labels.open() as stream:
        if next(stream).strip()!="ImageID,Source,LabelName,Confidence":
            raise ValueError("Unexpected verified-label schema")
        for line in stream:
            image,sep,rest=line.partition(",")
            if image not in ids or not sep:
                continue
            method,mid,confidence=rest.strip().split(",")
            if method not in {"verification","crowdsource-verification"} or mid not in classes:
                continue
            if float(confidence)==0:
                negatives[image].add(classes[mid])
            elif float(confidence)==1:
                positives[image].add(classes[mid])
    with labels.open("rb") as stream:
        annotation_sha=hashlib.file_digest(stream,"sha256").hexdigest()
    stats=Counter()
    for image,r in ids.items():
        absent=negatives[image]-positives[image]-{b["ingredient_id"] for b in r["boxes"]}
        additions=absent-set(r.get("verified_absent",[]))
        if additions:
            r["verified_absent"]=sorted(absent|set(r.get("verified_absent",[])))
            r["absence_review_evidence"]={"dataset":"Open Images V7","source":"human_verified_image_labels",
                                         "annotation_sha256":annotation_sha,"image_id":image}
            stats.update(additions)
    if not stats:
        raise ValueError("No new verified absence evidence")
    output.mkdir(parents=True,exist_ok=True)
    for row in cohort:
        dest=output/row["path"]
        dest.parent.mkdir(parents=True,exist_ok=True)
        if not dest.exists():
            os.link(base.parent/row["path"],dest)
    payload=json.dumps(cohort,ensure_ascii=False,indent=2).encode()
    audit={"new_image_class_absences":sum(stats.values()),"classes_with_new_absence":len(stats),
           "by_class":dict(stats),"annotation_sha256":annotation_sha,"warm_start":"f967b73d6c77ffe7"}
    audit_payload=json.dumps(audit,ensure_ascii=False,indent=2).encode()
    for name,data in (("manifest.json",payload),("weak-audit.json",audit_payload),
        ("quality-receipt.json",json.dumps({
            "policy":"cookwhat-weak-partial-v1","manifest_sha256":hashlib.sha256(payload).hexdigest(),
            "audit_sha256":hashlib.sha256(audit_payload).hexdigest(),
            "warm_start":"f967b73d6c77ffe7"}).encode())):
        dest=output/name
        temporary=dest.with_suffix(".tmp")
        temporary.write_bytes(data)
        temporary.replace(dest)
    return audit
