"""Measure the confidence frontier on frozen detector outputs without selecting a threshold."""
import argparse
from collections import Counter
import json
from pathlib import Path


def frontier(result, truth, classes, thresholds):
    if any(value<result["score_threshold"] for value in thresholds):
        raise ValueError("Archived detections are truncated below their original threshold")
    return [dict(threshold=t,**count(result["per_image"],truth,classes,t)) for t in thresholds]


def count(rows, reference, classes, threshold):
    totals=Counter()
    for row in rows:
        truth=set(reference[row["id"]]["truth"])
        supported=truth & classes
        accepted={d["name"] for d in row["detections"] if d["confidence"]>=threshold}
        totals["images"]+=1
        totals["accepted"]+=len(accepted)
        totals["hits"]+=len(accepted & supported)
        totals["known_truth"]+=len(supported)
        if truth and not supported:
            totals["out_of_vocabulary_images"]+=1
            totals["out_of_vocabulary_false_accepts"]+=bool(accepted)
        if not truth:
            totals["no_food_images"]+=1
            totals["no_food_false_accepts"]+=bool(accepted)
    return dict(totals)


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("models",type=Path)
    parser.add_argument("roster",type=Path)
    args=parser.parse_args()
    with args.roster.open() as stream:
        truth={r["id"]:r for r in map(json.loads,stream)}
    report={}
    for path in sorted(args.models.glob("*/pi-diagnostic.json")):
        result=json.loads(path.read_text())
        model=json.loads(path.with_name("experiment.json").read_text())
        report[path.parent.name]=frontier(result,truth,set(model["classes"]),[.35,.5,.65,.8,.9,.95,.99])
    print(json.dumps(report,indent=2))
