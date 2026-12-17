"""Score restricted experiments without treating incomplete dev labels as negatives."""
import argparse
from collections import Counter
import json
from pathlib import Path


def overlap(a,b):
    def edges(r):
        x,y,w,h=r
        return x-w/2,y-h/2,x+w/2,y+h/2
    x,y,u,v=edges(a)
    i,j,k,l=edges(b)
    area=max(0,min(u,k)-max(x,i))*max(0,min(v,l)-max(y,j))
    return area/(a[2]*a[3]+b[2]*b[3]-area) if area else 0


def score_dev(path):
    counts=Counter()
    for r in json.loads(path.read_text()):
        truth=set(r["target_classes"])
        counts["images"]+=1
        counts["known_identity_hits_at_10"]+=len(truth & set(r["labels"]))
        counts["known_identity_targets"]+=len(truth)
        predictions=list(zip(r["labels"],r["boxes_cxcywh"],strict=True))
        for cls,box in zip(r["target_classes"],r["target_boxes_cxcywh"],strict=True):
            counts["known_box_targets"]+=1
            scores=[overlap(box,p) if cls==label else 0 for label,p in predictions]
            if max(scores,default=0)>=.5:
                predictions.pop(scores.index(max(scores)))
                counts["known_box_hits_at_10_iou_50"]+=1
    return dict(counts)


def score_scene(path, reference, classes):
    counts=Counter()
    for r in json.loads(path.read_text())["per_image"]:
        true=set(reference[r["id"]]["truth"])
        scoped=true & classes
        predicted={hit["name"] for hit in r["detections"]}
        counts["images"]+=1
        counts["scoped_truth"]+=len(scoped)
        counts["all_truth"]+=len(true)
        counts["matched"]+=len(scoped & predicted)
        counts["predicted"]+=len(predicted)
        counts["multifood_images"]+=len(true)>1
        counts["multifood_complete"]+=len(true)>1 and bool(true <= predicted)
        counts["out_of_vocab_only_images"]+=bool(true) and not scoped
        counts["out_of_vocab_only_with_prediction"]+=bool(true) and not scoped and bool(predicted)
    return dict(counts)


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("results",type=Path)
    parser.add_argument("reference",type=Path)
    args=parser.parse_args()
    ref={r["id"]:r for r in map(json.loads,args.reference.open())}
    result={}
    for path in sorted(args.results.glob("*/dev.json")):
        result[path.parent.name]={"dev":score_dev(path)}
        pi=path.with_name("pi-diagnostic.json")
        if pi.exists():
            classes=set(json.loads(path.with_name("experiment.json").read_text())["classes"])
            result[path.parent.name]["pi_scene"]=score_scene(pi,ref,classes)
            summary=json.loads(pi.read_text())
            result[path.parent.name]["pi_inference_seconds"]={k:summary[k] for k in ("p50_seconds","p95_seconds")}
    print(json.dumps(result,indent=2))
