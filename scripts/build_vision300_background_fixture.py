"""Append licensed photos with explicit Open Images class-specific negatives."""
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
import csv
import hashlib
from itertools import groupby
import json
import os
from pathlib import Path

from scripts.build_vision300_beta_fixture import perceptual
from scripts.report_vision100_coverage import rows
from scripts.stage_openimages_ingredients import acquire

WARM = "637a66cb35f7ab68"


def build(root, base, targets, diagnostic, output):
    cohort=json.loads(base.read_text())
    vocabulary={b["ingredient_id"] for r in cohort for b in r["boxes"]}
    records=json.loads(targets.read_text())["targets"]
    english={r["labels"]["en"].casefold():r["ingredient_id"] for r in records}
    unique=Counter(r["labels"]["en"].casefold() for r in records)
    with (root/"oi-v7-class-descriptions.csv").open() as stream:
        mapping={mid:english[label.casefold()] for mid,label in csv.reader(stream)
                 if unique[label.casefold()]==1 and english[label.casefold()] in vocabulary}
    ids={r["id"].removeprefix("openimages-v7:") for r in cohort}
    output.mkdir(parents=True,exist_ok=True)
    (output/"images").mkdir(exist_ok=True)
    selection=output/"negative-selection.jsonl"
    labels=root/"beta-production/oidv7-human-labels.csv"
    wanted=set(mapping)|{"/m/02wbm"}
    if not selection.exists():
        by_class=Counter()
        chosen={}
        with labels.open() as stream:
            next(stream)
            parsed=(line.strip().split(",",3) for line in stream)
            relevant=(row for row in parsed if len(row)==4 and row[2] in wanted
                      and row[1] in {"verification","crowdsource-verification"})
            for image,items in groupby(relevant,key=lambda row:row[0]):
                entries=list(items)
                if image in ids or not any(mid=="/m/02wbm" and confidence in {"0","0.0"}
                                           for _,_,mid,confidence in entries):
                    continue
                absent={mapping[mid] for _,method,mid,c in entries 
                        if mid in mapping and c in {"0","0.0"} and method in {"verification","crowdsource-verification"}}
                positive={mapping[mid] for _,_,mid,c in entries if mid in mapping and c in {"1","1.0"}}
                absent-=positive
                if len(absent)<2 or all(by_class[c]>=12 for c in absent):
                    continue
                chosen[image]=sorted(absent)
                by_class.update(absent)
                if len(chosen)>=1000:
                    break
        legacy=root.parent/"hybrid-scale"
        temporary=selection.with_suffix(".tmp")
        with (legacy/"sources/oid-train-images.csv").open() as stream,temporary.open("w") as out:
            for a in csv.DictReader(stream):
                image=a["ImageID"]
                if image not in chosen or not a["Author"] or not a["OriginalLandingURL"]:
                    continue
                if not a["License"].startswith(("https://creativecommons.org/licenses/by/","http://creativecommons.org/licenses/by/")):
                    continue
                out.write(json.dumps({"image_id":image,"path":f"images/negative-{image}.jpg",
                    "source_url":a["OriginalLandingURL"],"license":a["License"],
                    "group":a["AuthorProfileURL"] or a["Author"],"absence":chosen[image]},ensure_ascii=False)+"\n")
        temporary.replace(selection)
    held=[perceptual(base.parent/r["path"])[0] for r in cohort if r["split"]=="dev"]
    held.extend(perceptual(diagnostic.parent/r["path"])[0] for r in rows(diagnostic))
    digest_set={r["sha256"] for r in cohort}|{r["sha256"] for r in rows(diagnostic)}
    dev_groups={r["group"] for r in cohort if r["split"]=="dev"}
    with labels.open("rb") as stream:
        source_sha=hashlib.file_digest(stream,"sha256").hexdigest()
    added=[]
    with ThreadPoolExecutor(max_workers=8) as pool:
        for record in pool.map(lambda row:acquire(row,output),list(rows(selection))):
            if record["status"]=="download_error" or record["sha256"] in digest_set or record["group"] in dev_groups:
                continue
            try:
                dhash,size=perceptual(output/record["path"])
            except (OSError,ValueError,TypeError):
                continue
            if any((dhash^h).bit_count()<=6 for h in held):
                continue
            digest_set.add(record["sha256"])
            added.append({"id":"background:"+record["image_id"],"path":record["path"],"sha256":record["sha256"],
                          "size":size,"boxes":[],"grade":"Bronze","weight":1.0,"split":"train",
                          "group":record["group"],"source_url":record["source_url"],"license":record["license"],
                          "verified_absent":record["absence"],
                          "absence_review_evidence":{"dataset":"Open Images V7","source":"human_verified_image_labels",
                             "annotation_sha256":source_sha,"image_id":record["image_id"]}})
    if not added:
        raise ValueError("No licensed background images with explicit class negatives")
    for row in cohort:
        dest=output/row["path"]
        if not dest.exists():
            os.link(base.parent/row["path"],dest)
    payload=json.dumps(cohort+added,ensure_ascii=False,indent=2).encode()
    audit={"new_images":len(added),"class_absence_facts":sum(len(r["verified_absent"]) for r in added),
           "classes":len({c for r in added for c in r["verified_absent"]}),"warm_start":WARM}
    evidence=json.dumps(audit,ensure_ascii=False,indent=2).encode()
    for name,value in (("manifest.json",payload),("weak-audit.json",evidence),
         ("quality-receipt.json",json.dumps({"policy":"cookwhat-weak-partial-v1",
          "manifest_sha256":hashlib.sha256(payload).hexdigest(),
          "audit_sha256":hashlib.sha256(evidence).hexdigest(),"warm_start":WARM}).encode())):
        dest=output/name
        temporary=dest.with_suffix(".tmp")
        temporary.write_bytes(value)
        temporary.replace(dest)
    return audit
