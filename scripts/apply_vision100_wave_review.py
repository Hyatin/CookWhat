"""Reconcile human box decisions and report per-stratum calibration observations."""
import argparse
from collections import Counter, defaultdict
import hashlib
import json
import math
from pathlib import Path

from scripts.report_vision100_coverage import rows


def apply(packet, decisions, targets, output):
    sample={r["id"]:r for r in rows(packet)}
    allowed={r["ingredient_id"] for r in json.loads(targets.read_text())["targets"]}
    stats=defaultdict(Counter)
    accepted=[]
    seen=set()
    for review in rows(decisions):
        ident=review["image_id"]
        row=sample.get(ident)
        if (row is None or ident in seen or row["sha256"]!=review["sha256"]
                or not review.get("reviewer","").strip()):
            raise ValueError(f"{ident}: invalid decision provenance")
        seen.add(ident)
        choice=review["decision"]
        if choice not in {"confirm","correct","reject","uncertain"}:
            raise ValueError(f"{ident}: invalid decision")
        stratum=tuple([row["sampling_stratum"][0],*row["sampling_stratum"][1]])
        stats[stratum][choice]+=1
        if choice!="confirm":
            # Mixed or corrected scenes require the exact valid positive set to be confirmed separately.
            continue
        if review.get("box_edits"):
            raise ValueError(f"{ident}: confirmation conflicts with box edits")
        for box in row["boxes"]:
            x,y,w,h=box["bbox"]
            if (box["ingredient_id"] not in allowed or not all(math.isfinite(v) for v in (x,y,w,h))
                    or not (x>=0 and y>=0 and w>0 and h>0 and x+w<=row["width"]+1e-5 and y+h<=row["height"]+1e-5)):
                raise ValueError(f"{ident}: invalid confirmed box")
        accepted.append({"id":ident,"sha256":row["sha256"],"reviewer":review["reviewer"],"boxes":row["boxes"],
                         "evidence_tier":"human_confirmed_partial","exhaustive_for_experiment_vocabulary":False,
                         "experimental_use":"calibration_only"})
    output.mkdir(parents=True,exist_ok=True)
    (output/"confirmed-calibration.jsonl").write_text("".join(json.dumps(r,ensure_ascii=False)+"\n" for r in accepted))
    summary={"frozen_images":len(sample),"decisions_received":len(seen),"confirmed":len(accepted),
             "review_sha256":hashlib.sha256(decisions.read_bytes()).hexdigest(),
             "observed_strata":[{"ingredient_id":s[0],"semantic_support":s[1],"localization_support":s[2],
                                  "outcomes":counts} for s,counts in sorted(stats.items())],
             "promotion":"none; review evidence restricted to observed strata"}
    (output/"calibration.json").write_text(json.dumps(summary,ensure_ascii=False,indent=2))


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    for name in ("packet","decisions","targets","output"):
        parser.add_argument(name,type=Path)
    args=parser.parse_args()
    apply(args.packet,args.decisions,args.targets,args.output)
