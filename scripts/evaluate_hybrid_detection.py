"""Score two exported detector result sets against the same independent kitchen boxes."""
import argparse
from collections import Counter
import contextlib
import io
import json
import math
from pathlib import Path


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
        report[path.stem] = stats
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("ground_truth", type=Path)
    parser.add_argument("predictions", type=Path, nargs=2)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    args.output.write_text(json.dumps(evaluate(args.ground_truth, args.predictions), indent=2) + "\n")
