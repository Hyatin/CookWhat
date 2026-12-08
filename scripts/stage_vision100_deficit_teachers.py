"""Stage licensed weak identity candidates for new, disjoint teacher inference."""
import argparse
from collections import Counter, defaultdict
import hashlib
import json
import os
from pathlib import Path

from scripts.report_vision100_coverage import rows


def stage(sources, exclude, targets, output, cap):
    excluded={r["sha256"] for file in exclude for r in rows(file) if r.get("sha256")}
    lexicon={r["ingredient_id"]:r["labels"]["en"].lower() for r in json.loads(targets.read_text())["targets"]}
    grouped=defaultdict(list)
    for source in sources:
        for record in rows(source/"assets.jsonl"):
            label=record["ingredient_hint"]
            if label in lexicon and record["sha256"] not in excluded:
                grouped[label].append((source,record))
    output.mkdir(parents=True,exist_ok=True)
    (output/"images").mkdir(exist_ok=True)
    counts=Counter()
    groups=set()
    for label, assets in sorted(grouped.items(),key=lambda x:(len(x[1]),x[0])):
        for source, record in sorted(assets,key=lambda item:item[1]["sha256"]):
            if counts[label]>=cap:
                break
            digest=record["sha256"]
            group=record["source_group_id"]
            if digest in excluded or group in groups:
                continue
            path=source/record["path"]
            if hashlib.sha256(path.read_bytes()).hexdigest()!=digest:
                raise ValueError(f"{path}: asset digest changed")
            dest=output/"images"/(digest+".jpg")
            if not dest.exists():
                os.link(path,dest)
            groups.add(group)
            excluded.add(digest)
            counts[label]+=1
            yield {"id":record["source_asset_id"],"sha256":digest,"path":str(dest.relative_to(output)),
                   "truth":[],"source_hint":label,"source_group_id":group,"stratum":"weak_identity",
                   "source_url":record["source_url"],"source_license":record["license_url"]}


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("targets",type=Path)
    parser.add_argument("output",type=Path)
    parser.add_argument("--source",type=Path,action="append",required=True)
    parser.add_argument("--exclude",type=Path,action="append",default=[])
    parser.add_argument("--cap",type=int,default=80)
    args=parser.parse_args()
    args.output.mkdir(parents=True,exist_ok=True)
    reference=args.output/"reference.jsonl"
    if reference.exists():
        raise ValueError("Frozen teacher wave already exists")
    records=list(stage(args.source,args.exclude,args.targets,args.output,args.cap))
    reference.write_text("".join(json.dumps(r,ensure_ascii=False)+"\n" for r in records))
    lexicon={r["ingredient_id"]:r["labels"]["en"].lower().replace("(fresh)","").strip()
             for r in json.loads(args.targets.read_text())["targets"]}
    names=sorted({lexicon[r["source_hint"]] for r in records})
    (args.output/"dino-classes.json").write_text(json.dumps(names,ensure_ascii=False))
    print(json.dumps({"photos":len(records),"classes":len(names),"class_counts":Counter(r["source_hint"] for r in records)},ensure_ascii=False))
