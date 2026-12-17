"""Preserve new-image teacher proposals alongside rights and weak source labels."""
import argparse
import json
from pathlib import Path
from collections import Counter

from scripts.score_ingredient_list_benchmark import score


def rows(path):
    with path.open() as stream:
        return list(map(json.loads, stream))


def fuse(manifest, aliases, dino, vlm, output):
    sources = {r["sha256"]:r for r in rows(manifest)}
    truth = {r["sha256"]:{"id":r["sha256"],"sha256":r["sha256"],"truth":[r["ingredient_id"]]}
             for r in sources.values()}
    names = json.loads(aliases.read_text())
    dino_rows, vlm_rows = rows(dino), rows(vlm)
    evidence = {t:{r["id"]:r for r in items} for t,items in (("dino",dino_rows),("vlm",vlm_rows))}
    if set(truth)!=set(evidence["dino"]) or set(truth)!=set(evidence["vlm"]):
        raise ValueError("Both teachers must cover the entire acquisition manifest")
    scores = {name:{r["id"]:r for r in score(truth,names,predictions)["per_image"]}
              for name,predictions in (("dino",dino_rows),("vlm",vlm_rows))}
    results = []
    counts = Counter()
    for key,source in sources.items():
        native_dino, native_vlm = evidence["dino"][key], evidence["vlm"][key]
        agreement = source["ingredient_id"] in set(scores["dino"][key]["mapped"]) & set(scores["vlm"][key]["mapped"])
        packaged = source["ingredient_id"] in {"milk","sour_cream","yogurt"}
        reason = "requires_packaging_evidence" if packaged else "teacher_agreement" if agreement else "class_conflict"
        counts[reason] += 1
        results.append({"sha256":key,"source":source,"image_size":native_dino["image_size"],
                        "dino_proposals":native_dino["predictions"],"vlm_proposals":native_vlm["predictions"],
                        "vlm_raw":native_vlm["raw"],"review_reason":reason,
                        "grade":"Bronze","approved_for_training":False})
    output.write_text("".join(json.dumps(r,ensure_ascii=False)+"\n" for r in results))
    print(json.dumps({"images":len(results),"review_routing":counts,"grade":"Bronze"}))


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    for name in ("manifest","aliases","dino","vlm","output"):
        parser.add_argument(name,type=Path)
    args=parser.parse_args()
    fuse(args.manifest,args.aliases,args.dino,args.vlm,args.output)
