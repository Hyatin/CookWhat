"""Score two exported detector result sets against the same independent kitchen boxes."""
import argparse
from collections import Counter
import contextlib
import io
import json
import math
from pathlib import Path


def iou(a,b):
    x,y,w,h=a
    u,v,j,k=b
    overlap=max(0,min(x+w,u+j)-max(x,u))*max(0,min(y+h,v+k)-max(y,v))
    return overlap/(w*h+j*k-overlap) if w*h+j*k-overlap else 0


def operating_point(truth,predictions,threshold):
    from collections import defaultdict

    all_truth=defaultdict(list)
    all_predictions=defaultdict(list)
    for row in truth["annotations"]:
        all_truth[row["image_id"]].append(row)
    for row in predictions:
        if row["score"]>=threshold:
            all_predictions[row["image_id"]].append(row)
    metrics=defaultdict(Counter)
    multi_count=complete=negative_count=false_positive_negative=0
    for image in truth["images"]:
        iid=image["id"]
        labels=all_truth[iid]
        found=set()
        predicted=sorted(all_predictions[iid],key=lambda r:-r["score"])
        for r in predicted:
            candidates=[(iou(r["bbox"],item["bbox"]),i) for i,item in enumerate(labels)
                        if i not in found and r["category_id"]==item["category_id"]]
            overlap,index=max(candidates,default=(0,-1))
            if overlap>=.5:
                found.add(index)
                metrics[r["category_id"]]["tp"]+=1
            else:
                metrics[r["category_id"]]["fp"]+=1
        for i,item in enumerate(labels):
            if i not in found:
                metrics[item["category_id"]]["fn"]+=1
        if len({item["category_id"] for item in labels})>=2:
            multi_count+=1
            complete+=len(found)==len(labels)
        if not labels:
            negative_count+=1
            false_positive_negative+=bool(predicted)
    per_class={}
    for category in truth["categories"]:
        values=metrics[category["id"]]
        tp,fp,fn=(values[key] for key in ("tp","fp","fn"))
        per_class[category["name"]]={"tp":tp,"fp":fp,"fn":fn,"precision":tp/(tp+fp) if tp+fp else None,
                                     "recall":tp/(tp+fn) if tp+fn else None,
                                     "f1":2*tp/(2*tp+fp+fn) if 2*tp+fp+fn else None}
    return {"score_threshold":threshold,"iou_threshold":.5,"by_class":per_class,
            "multi_scene_count":multi_count,"multi_scene_complete":complete,
            "negative_scene_count":negative_count,"negative_scene_false_positive":false_positive_negative}


def evaluate(ground_truth, result_paths):
    from pycocotools.coco import COCO
    from pycocotools.cocoeval import COCOeval

    annotations = json.loads(ground_truth.read_text())
    images = annotations["images"]
    if not images or any(i.get("domain") != "cookwhat_kitchen" or i.get("split") != "test" for i in images):
        raise ValueError("An independent CookWhat kitchen test set is required")
    if len({a["image_id"] for a in annotations["annotations"]}) == 0:
        raise ValueError("The test set needs reviewed detection boxes")
    if not any(count > 1 for count in Counter(
            a["image_id"] for a in annotations["annotations"]).values()):
        raise ValueError("The test set has no multi-ingredient scenes")
    expected = {i["id"] for i in images}
    data = COCO(str(ground_truth))
    report = {}
    for path in result_paths:
        trial = json.loads(path.read_text())
        latency = {int(k): float(v) for k, v in trial["latency_ms"].items()}
        if latency.keys() != expected or any(v <= 0 or not math.isfinite(v) for v in latency.values()):
            raise ValueError(f"{path}: latency must cover the same independent images")
        detections = trial["detections"]
        threshold = trial["locked_score_threshold"]
        if not 0 <= threshold <= 1 or any(r["image_id"] not in expected for r in detections):
            raise ValueError(f"{path}: invalid threshold or prediction image ID")
        if not detections:
            stats = {"mAP": 0.0, "AP50": 0.0, "AR100": 0.0}
        else:
            detected = data.loadRes(detections)
            with contextlib.redirect_stdout(io.StringIO()):
                evaluator = COCOeval(data, detected, "bbox")
                evaluator.params.imgIds = sorted(expected)
                evaluator.evaluate()
                evaluator.accumulate()
                evaluator.summarize()
            stats = dict(zip(("mAP", "AP50", "AR100"), map(float, evaluator.stats[[0, 1, 8]])))
        ordered = sorted(latency.values())
        stats["p95_ms"] = ordered[math.ceil(0.95 * len(ordered)) - 1]
        stats["test_images"] = len(ordered)
        stats["operating_point"] = operating_point(annotations,detections,threshold)
        report[path.stem] = stats
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("ground_truth", type=Path)
    parser.add_argument("predictions", type=Path, nargs=2)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    args.output.write_text(json.dumps(evaluate(args.ground_truth, args.predictions), indent=2) + "\n")
