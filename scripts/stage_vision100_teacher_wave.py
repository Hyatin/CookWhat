"""Freeze an incremental teacher wave from new assets without reusing reference photos."""
import argparse
from collections import Counter, defaultdict
import hashlib
import json
import os
from pathlib import Path


def build(args):
    targets={r["ingredient_id"] for r in json.loads(args.targets.read_text())["targets"]}
    original={r["sha256"] for r in map(json.loads,args.exclude.open()) if r.get("sha256")}
    assets={}
    with (args.source/"assets.jsonl").open() as stream:
        for line in stream:
            if not line.endswith("\n"):
                break
            row=json.loads(line)
            if row["status"]=="staged_upstream_boxes" and row["sha256"] not in original:
                assets[row["image_id"]]=row
    pool=defaultdict(list)
    for row in assets.values():
        for key in {b["ingredient_id"] for b in row["boxes"]} & targets:
            pool[key].append(row)
    for key in pool:
        pool[key].sort(key=lambda row:hashlib.sha256((key+row["sha256"]).encode()).digest(),reverse=True)
    chosen={}
    groups=set()
    digests=set()
    while len(chosen)<args.count and any(pool.values()):
        for key in sorted(pool,key=lambda k:(len(pool[k]),k)):
            while pool[key]:
                row=pool[key].pop()
                group=row.get("author_profile") or row["author"]
                if group in groups or row["sha256"] in digests:
                    continue
                groups.add(group)
                digests.add(row["sha256"])
                chosen[row["image_id"]]=row
                break
            if len(chosen)>=args.count:
                break
    if not chosen:
        raise ValueError("No newly available licensed assets")
    args.output.mkdir(parents=True,exist_ok=True)
    (args.output/"images").mkdir(exist_ok=True)
    counts=Counter()
    with (args.output/"reference.jsonl").open("w") as out:
        for row in chosen.values():
            path=args.source/row["path"]
            if hashlib.sha256(path.read_bytes()).hexdigest()!=row["sha256"]:
                raise ValueError(f"{path}: source hash changed")
            dest=args.output/row["path"]
            if not dest.exists():
                os.link(path,dest)
            labels=sorted({b["ingredient_id"] for b in row["boxes"]} & targets)
            ids=[hashlib.sha256(json.dumps([row["image_id"],b["mid"],b["bbox_xyxy_normalized"]]).encode()).hexdigest()
                 for b in row["boxes"]]
            counts.update(labels)
            ref={"id":row["image_id"],"sha256":row["sha256"],"path":row["path"],
                 "stratum":"new_openimages_increment","truth":labels,"upstream_box_ids":ids,
                 "source_boxes":row["boxes"],"source_url":row["landing_url"],"source_license":row["license"]}
            out.write(json.dumps(ref,ensure_ascii=False)+"\n")
    print(json.dumps({"unique_images":len(chosen),"source_group_count":len(groups),"class_incidence":counts},
                     ensure_ascii=False,indent=2))


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    for name in ("source","targets","exclude","output"):
        parser.add_argument(name,type=Path)
    parser.add_argument("--count",type=int,default=1024)
    build(parser.parse_args())
