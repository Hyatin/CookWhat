"""Join additional semantic teacher evidence to preserved box IDs as Bronze review evidence."""
import argparse
from collections import defaultdict
import json
from pathlib import Path

from scripts.score_ingredient_list_benchmark import score


def load(path):
    with path.open() as stream:
        return list(map(json.loads,stream))


def fuse(roster, aliases, predictions, output):
    ids = {row["id"]: row for row in roster}
    raw = {row["id"]: row for row in predictions}
    compared = score(ids, aliases, predictions)
    with output.open("w") as stream:
        for comparison in compared["per_image"]:
            key = comparison["id"]
            original = ids[key]
            state_candidates = defaultdict(list)
            for item in raw[key]["predictions"]:
                if item.get("state"):
                    state_candidates[item["state"]].append(item.get("name"))
            row = {"image_id":key,"sha256":original["sha256"],"stratum":original["stratum"],
                   "upstream_box_ids":original["upstream_box_ids"],"upstream_class_ids":original["truth"],
                   "semantic_candidates":comparison["mapped"],"state_candidates":state_candidates,
                   "upstream_classes_not_supported_by_semantic_teacher":comparison["missing"],
                   "semantic_only_candidates":comparison["extra"],"unresolved_names":comparison["unresolved"],
                   "quality_grade":"Bronze","training_approved":False}
            stream.write(json.dumps(row,ensure_ascii=False)+"\n")
    print(json.dumps({"compared":compared["scored_images"],"input":len(roster),
                      "exact_set_agreement":compared["counts"]["exact"],
                      "upstream_label_reference_is_unverified":True}))


if __name__ == "__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    for name in ("roster","aliases","predictions","output"):
        parser.add_argument(name,type=Path)
    args=parser.parse_args()
    fuse(load(args.roster),json.loads(args.aliases.read_text()),load(args.predictions),args.output)
