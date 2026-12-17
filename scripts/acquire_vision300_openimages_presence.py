"""Acquire asset-licensed Open Images candidates using human-verified image labels."""
import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
import csv
import json
from pathlib import Path

from scripts.report_vision100_coverage import rows
from scripts.stage_openimages_ingredients import acquire


def run(args):
    targets=json.loads(args.targets.read_text())["targets"]
    names={r["labels"]["en"].casefold():r["ingredient_id"] for r in targets}
    counts=Counter(r["labels"]["en"].casefold() for r in targets)
    with args.classes.open() as stream:
        mapping={mid:names[en.casefold()] for mid,en in csv.reader(stream)
                 if counts[en.casefold()]==1 and names[en.casefold()]!="date"}
    if args.inventory:
        aliases={}
        for entity in rows(args.inventory):
            for synonym in entity.get("names",{}).get("en",[]):
                aliases.setdefault(synonym["name"].casefold(),set()).add(entity["ingredient_id"])
        queue={r["ingredient_id"] for r in targets}
        with args.classes.open() as stream:
            for mid,label in csv.reader(stream):
                matches=aliases.get(label.casefold(),set())
                if mid not in mapping and len(matches)==1:
                    target=next(iter(matches))
                    if target in queue:
                        mapping[mid]=target
    for key in ["uncooked_rice","rice","chicken","pork","fish"]:
        mapping={mid:label for mid,label in mapping.items() if label!=key}
    if args.coverage:
        coverage={r["ingredient_id"]:r["source_candidate_images"]
                  for r in json.loads(args.coverage.read_text())["per_target"]}
        mapping={mid:label for mid,label in mapping.items() if coverage.get(label,0)<150}
    args.output.mkdir(parents=True,exist_ok=True)
    (args.output/"images").mkdir(exist_ok=True)
    assets=args.output/"assets.jsonl"
    selection=args.output/"selection.jsonl"
    if not selection.exists():
        excluded={r["image_id"] for path in args.exclude for r in rows(path) if r.get("image_id")}
        chosen={}
        by_class=Counter()
        with args.labels.open() as stream:
            next(stream)
            for line in stream:
                img,sep,body=line.partition(",")
                if img in excluded or img in chosen or not sep:
                    continue
                method,mid,conf=body.strip().split(",")
                if (method not in {"verification","crowdsource-verification"}
                        or mid not in mapping or conf not in {"1","1.0"}):
                    continue
                label=mapping[mid]
                if by_class[label]<args.per_class*2:
                    by_class[label]+=1
                    chosen[img]=(label,mid)
        temporary=selection.with_suffix(".part")
        available=Counter()
        with args.metadata.open() as stream, temporary.open("w") as out:
            for a in csv.DictReader(stream):
                image=a["ImageID"]
                if image not in chosen or not a["Author"] or not a["OriginalLandingURL"]:
                    continue
                if not a["License"].startswith(("https://creativecommons.org/licenses/by/","http://creativecommons.org/licenses/by/")):
                    continue
                label,mid=chosen[image]
                if available[label]>=args.per_class:
                    continue
                available[label]+=1
                row={"image_id":image,"source_asset_id":"openimages-v7:"+image,"ingredient_hint":label,
                     "source_mid":mid,"source_label":"human_verified_presence_only",
                     "source_group_id":a["AuthorProfileURL"] or a["Author"],
                     "source_url":a["OriginalLandingURL"],"license_url":a["License"],
                     "original_url":a["OriginalURL"],"creator":a["Author"],
                     "path":f"images/{image}.jpg","grade":"Bronze","boxes":[]}
                out.write(json.dumps(row,ensure_ascii=False)+"\n")
        temporary.replace(selection)
    saved={r["image_id"] for r in rows(assets)}
    digests={r["sha256"] for r in rows(assets)}
    digests.update(r["sha256"] for path in args.exclude for r in rows(path) if r.get("sha256"))
    pending=[r for r in rows(selection) if r["image_id"] not in saved]
    with assets.open("a",buffering=1) as out, ThreadPoolExecutor(max_workers=8) as pool:
        for record in pool.map(lambda row:acquire(row,args.output),pending):
            if record["status"]=="download_error" or record["sha256"] in digests:
                continue
            digests.add(record["sha256"])
            record["status"]="staged_weak_presence"
            out.write(json.dumps(record,ensure_ascii=False)+"\n")
    print(json.dumps({"class_routes":len(mapping),"saved":dict(Counter(r["ingredient_hint"] for r in rows(assets)))},ensure_ascii=False))


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    for name in ("targets","classes","labels","metadata","output"):
        p.add_argument(name,type=Path)
    p.add_argument("--coverage",type=Path)
    p.add_argument("--inventory",type=Path)
    p.add_argument("--exclude",type=Path,action="append",default=[])
    p.add_argument("--per-class",type=int,default=80)
    run(p.parse_args())
