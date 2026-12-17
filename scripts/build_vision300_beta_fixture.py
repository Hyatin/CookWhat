"""Reconcile wave review and freeze partial supervision for incremental Beta training."""
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import math
import os

import numpy as np
from PIL import Image, ImageOps
from scipy.fft import dctn

from scripts.report_vision100_coverage import rows

# Coarse, distinctive raw identities with directly mapped upstream labels.
SILVER_SCOPE = {"asparagus", "bread", "grape", "pumpkin", "strawberry"}


def perceptual(path):
    with Image.open(path) as raw:
        image=ImageOps.exif_transpose(raw)
        gray=image.convert("L").resize((32,32),Image.Resampling.LANCZOS)
        block=dctn(np.asarray(gray,dtype=float),norm="ortho")[:8,:8].ravel()
        return int("".join("1" if v>np.median(block[1:]) else "0" for v in block),2),image.size


def safe_box(box, width, height, allowed):
    x,y,w,h=box["bbox"]
    return (box["ingredient_id"] in allowed and all(math.isfinite(v) for v in (x,y,w,h))
            and x>=0 and y>=0 and w>0 and h>0 and x+w<=width+1e-5 and y+h<=height+1e-5)


def run(args):
    p=args.root
    targets={r["ingredient_id"] for r in json.loads(args.targets.read_text())["targets"]}
    wave=p/"teacher-wave-001"
    sample={r["id"]:r for r in rows(p/"wave001-review/sample.jsonl")}
    reviewed={}
    audit=[]
    counts=Counter()
    for decision in rows(args.review):
        key=decision["image_id"]
        item=sample[key]
        if key in reviewed or item["sha256"]!=decision["sha256"] or not decision.get("reviewer"):
            raise ValueError(f"{key}: review identity mismatch")
        boxes=item["boxes"]
        choice=decision["decision"]
        if choice=="correct" and decision.get("note","").strip().casefold()=="pumpkin" and len(boxes)==1 and not decision["box_edits"]:
            boxes=[{**boxes[0],"ingredient_id":"pumpkin"}]
        elif choice!="confirm" or decision["box_edits"]:
            boxes=[]
        counts[(item["sampling_stratum"][0],choice)]+=1
        included=[b for b in boxes if safe_box(b,item["width"],item["height"],targets)]
        reviewed[key]=included
        audit.append({**decision,"recognized_positive_boxes":included,"dropped_or_unresolved":len(item["boxes"])-len(included)})
    if set(reviewed)!=set(sample):
        raise ValueError("Review does not cover the frozen packet")
    eligible={label for label in SILVER_SCOPE if counts[(label,"confirm")]>=8 and not counts[(label,"correct")]}
    source={r["image_id"]:r for r in rows(p/"openimages-v2/assets.jsonl") if r.get("status")=="staged_upstream_boxes"}
    evidence={r["image_id"]:r for r in rows(p/"fused.wave001.jsonl")}
    args.output.mkdir(parents=True,exist_ok=True)
    (args.output/"images").mkdir(exist_ok=True)
    prepared=[]
    for item in rows(wave/"reference.jsonl"):
        key=item["id"]
        upstream=source[key]
        signal=evidence[key]
        if {item["sha256"],upstream["sha256"],signal["sha256"]} != {item["sha256"]}:
            raise ValueError(f"{key}: teacher identity mismatch")
        if not upstream["author"] or not upstream["license"].startswith(("https://creativecommons.org/licenses/by/","http://creativecommons.org/licenses/by/")):
            continue
        path=wave/item["path"]
        if hashlib.sha256(path.read_bytes()).hexdigest()!=item["sha256"]:
            raise ValueError(f"{key}: image digest mismatch")
        digest,size=perceptual(path)
        w,h=size
        if key in reviewed:
            accepted=reviewed[key] if size==(sample[key]["width"],sample[key]["height"]) else []
        else:
            accepted=[]
            for b,d in zip(item["source_boxes"],signal["box_evidence"],strict=True):
                if (b["ingredient_id"] not in eligible or b["mapping"]!="direct" or b["source"]!="xclick"
                        or not (d["localizer_max_iou"]>=.5 or d["semantic_support"])):
                    continue
                x,y,x2,y2=b["bbox_xyxy_normalized"]
                box={"id":d["upstream_box_id"],"ingredient_id":b["ingredient_id"],"bbox":[x*w,y*h,(x2-x)*w,(y2-y)*h]}
                if safe_box(box,w,h,targets):
                    accepted.append(box)
        if accepted:
            prepared.append((path,{"id":key,"sha256":item["sha256"],"size":size,"boxes":accepted,
                       "path":f"images/{key}.jpg","grade":"Gold" if key in reviewed else "Silver",
                       "weight":1.0 if key in reviewed else .35,"group":upstream["author_profile"] or upstream["author"],
                       "source_url":upstream["landing_url"],"license":upstream["license"],"phash":f"{digest:016x}"}))
    legacy=p/"detector-fixture-with-provenance"
    for r in json.loads((legacy/"manifest.json").read_text()):
        src=legacy/r["path"]
        digest,_=perceptual(src)
        prepared.append((src,{**r,"phash":f"{digest:016x}"}))
    # Stable reviewed holdouts. Pseudo labels never enter dev.
    dev_ids={r["id"] for _,r in prepared if r.get("split")=="dev"}
    primaries=Counter()
    for _,r in sorted(prepared,key=lambda pair:pair[1]["sha256"]):
        if r["id"] not in sample or r["grade"]!="Gold":
            continue
        label=sample[r["id"]]["sampling_stratum"][0]
        if primaries[label]<2 and counts[(label,"confirm")]>=5 and reviewed[r["id"]][0]["ingredient_id"]==label:
            dev_ids.add(r["id"])
            primaries[label]+=1
    dev=[r for _,r in prepared if r["id"] in dev_ids]
    excluded_groups={r["group"] for r in dev}
    evaluation=Path(args.diagnostic)
    independent_hashes=[perceptual(evaluation.parent/x["path"])[0] for x in rows(evaluation)]
    test_digests={x["sha256"] for x in rows(evaluation)}
    dev_hashes=[int(r["phash"],16) for r in dev]
    out=[]
    for src,r in prepared:
        if r["id"] in dev_ids:
            split="dev"
        elif (r["group"] in excluded_groups or r["sha256"] in test_digests
              or any((int(r["phash"],16)^h).bit_count()<=6 for h in dev_hashes+independent_hashes)):
            continue
        else:
            split="train"
        r={**r,"split":split}
        dest=args.output/r["path"]
        if not dest.exists():
            os.link(src,dest)
        out.append(r)
    train_classes={b["ingredient_id"] for r in out if r["split"]=="train" for b in r["boxes"]}
    out=[r for r in out if r["split"]=="train" or all(b["ingredient_id"] in train_classes for b in r["boxes"])]
    (args.output/"manifest.json").write_text(json.dumps(out,ensure_ascii=False,indent=2))
    (args.output/"review-audit.jsonl").write_text("".join(json.dumps(r,ensure_ascii=False)+"\n" for r in audit))
    summary={"counts":{f"{split}_{grade}":n for (split,grade),n in Counter((r["split"],r["grade"]) for r in out).items()},
             "review_decisions":dict(Counter(r["decision"] for r in audit)),
             "release_scope":sorted(eligible),"train_classes":sorted(train_classes),
             "boxes":dict(Counter(r["split"] for r in out for _ in r["boxes"])),
             "wave_review_observations":[{"class":label,"decision":decision,"images":n} for (label,decision),n in sorted(counts.items())],
             "scope":"Open Images wave-001 direct human source boxes only; low-weight partial Silver"}
    (args.output/"summary.json").write_text(json.dumps(summary,ensure_ascii=False,indent=2))
    print(json.dumps(summary,ensure_ascii=False))


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    for name in ("root","review","targets","diagnostic","output"):
        parser.add_argument(name,type=Path)
    run(parser.parse_args())
