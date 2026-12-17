"""Score HTTP results against editorial judgments, treating unjudged cards separately."""
import argparse
import json
from math import log2
from pathlib import Path
from statistics import mean

from scripts.verify_home_recommendations import CASES, GROUPS


def score(path):
    report = json.loads(path.read_text())
    rows = {}
    for (foods, expected), groups in zip(CASES, report["top_10"], strict=True):
        # The UI shows two distinct ranked lists. Score the top ten in each.
        lists = [groups[group] for group in GROUPS]
        shown = set().union(*lists)
        found = expected.intersection(shown)
        ideal = sum(1 / log2(i + 2) for i in range(len(expected)))
        dcg = max(sum(1 / log2(position + 2) for position, identifier in enumerate(ids)
                      if identifier in expected) for ids in lists)
        rows["+".join(foods)] = {
            "hit": bool(found), "recall_at_10_either_group": len(found) / len(expected),
            "judged_precision_lower_bound": len(found) / max(len(shown), 1),
            "ndcg_at_10_best_group": dcg / ideal,
            "expected_ids_found": sorted(found),
        }
    metrics = {key: mean(row[key] for row in rows.values()) for key in next(iter(rows.values()))
               if key != "expected_ids_found"}
    return {"metrics": metrics, "cases": rows}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("baseline", type=Path)
    parser.add_argument("candidate", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    report = {"baseline": score(args.baseline), "candidate": score(args.candidate)}
    args.output.write_text(json.dumps(report, indent=2) + "\n")
    print({k: r["metrics"] for k, r in report.items()})
