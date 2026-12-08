"""Audit agreement, spatial overlap and state evidence without granting labels."""
import argparse
from collections import Counter
import json
from pathlib import Path

from scripts.score_ingredient_list_benchmark import score
from scripts.triage_full_hybrid_evidence import iou


def read(path):
    with path.open() as stream:
        return list(map(json.loads,stream))


def join(roster, dino, semantic, aliases, output):
    expected={r["id"]:r for r in roster}
    local={r["id"]:r for r in dino}
    wide={r["id"]:r for r in semantic}
    assert len(expected)==len(roster) and len(local)==len(dino) and len(wide)==len(semantic)
    if set(expected)!=set(local) or set(expected)!=set(wide):
        raise ValueError("Both teachers must cover the frozen manifest")
    normalized={r["id"]:r for r in score(expected,aliases,semantic)["per_image"]}
    counts=Counter()
    with output.open("w") as stream:
        for key,image in expected.items():
            first,second=local[key],wide[key]
            if image["sha256"]!=first["sha256"] or image["sha256"]!=second["sha256"]:
                raise ValueError(f"{key}: teacher input hash mismatch")
            w,h=first["image_size"]
            agreement=[]
            for b,ident in zip(image["source_boxes"],image["upstream_box_ids"],strict=True):
                x,y,x2,y2=b["bbox_xyxy_normalized"]
                rect=[x*w,y*h,(x2-x)*w,(y2-y)*h]
                name={"黄瓜":"cucumber","凤梨":"pineapple"}.get(b["ingredient_id"],b["ingredient_id"].replace("_"," "))
                overlap=max((iou(rect,p["bbox_xyxy"]) for p in first["predictions"]
                             if p.get("name","").casefold()==name),default=0)
                corroboration=b["ingredient_id"] in normalized[key]["mapped"]
                counts["source_box_proposal"]+=1
                counts["both_teacher_support"]+=corroboration and overlap>=.5
                agreement.append({"upstream_box_id":ident,"source_id":b["ingredient_id"],
                                  "localizer_max_iou":overlap,"semantic_support":corroboration})
            counts["images"]+=1
            row={"image_id":key,"sha256":image["sha256"],"box_evidence":agreement,
                 "semantic_predictions":second["predictions"],"semantic_extras":normalized[key]["extra"],
                 "semantic_unresolved":normalized[key]["unresolved"],"grade":"Bronze",
                 "eligible_for_training":False}
            stream.write(json.dumps(row,ensure_ascii=False)+"\n")
    print(json.dumps(counts))


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    for name in ("roster","dino","semantic","aliases","output"):
        p.add_argument(name,type=Path)
    a=p.parse_args()
    join(read(a.roster),read(a.dino),read(a.semantic),json.loads(a.aliases.read_text()),a.output)
