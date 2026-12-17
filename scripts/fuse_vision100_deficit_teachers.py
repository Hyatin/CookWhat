"""Join partially complete weak-identity teacher outputs without granting labels."""
import argparse
from collections import Counter
import json
from pathlib import Path

from scripts.report_vision100_coverage import rows
from scripts.score_ingredient_list_benchmark import score


def indexed(path, reference):
    found={}
    for row in rows(path):
        ident=row["id"]
        if ident in found or ident not in reference or reference[ident]["sha256"]!=row["sha256"]:
            raise ValueError(f"{path}: duplicate or mismatched identity {ident}")
        found[ident]=row
    return found


def fuse(wave, synonyms, output):
    reference={r["id"]:r for r in rows(wave/"reference.jsonl")}
    dino=indexed(wave/"dino.jsonl",reference)
    semantic=indexed(wave/"internvl.jsonl",reference)
    normalized=({r["id"]:r for r in score(reference,synonyms,list(semantic.values()))["per_image"]}
                if semantic else {})
    counts=Counter({"frozen":len(reference),"dino":len(dino),"internvl":len(semantic)})
    temporary=output.with_suffix(".tmp")
    with temporary.open("w") as stream:
        for ident,src in reference.items():
            first=dino.get(ident)
            second=semantic.get(ident)
            if first is None and second is None:
                continue
            mapped=normalized.get(ident)
            support=mapped is not None and src["source_hint"] in mapped["mapped"]
            counts["both_models_observed"]+=first is not None and second is not None
            counts["semantic_supports_hint"]+=support
            stream.write(json.dumps({**src,"dino":first,"internvl":second,"normalized_semantic":mapped,
                         "semantic_supports_hint":support,"supervision":"Bronze_unverified",
                         "eligible_as_box_truth":False},ensure_ascii=False)+"\n")
    temporary.replace(output)
    return dict(counts)


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    for name in ("wave","aliases","output"):
        parser.add_argument(name,type=Path)
    args=parser.parse_args()
    print(json.dumps(fuse(args.wave,json.loads(args.aliases.read_text()),args.output)))
