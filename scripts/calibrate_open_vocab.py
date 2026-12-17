"""Bounded offline Phase C experiment. Run calibration before held-out testing."""
import argparse
import hashlib
import json
import math
from pathlib import Path
import time

from evaluate_open_vocab import metrics

ROOT = Path("data/vision/open_vocab")
PROMPTS = json.loads((ROOT / "prompts-v1.json").read_text())
FOOD = {
    "bell_pepper": ("bell pepper vegetable", "whole capsicum"),
    "broccoli": ("broccoli", "a head of fresh broccoli"),
    "carrot": ("carrot", "fresh carrots"),
    "chicken": ("raw chicken breast fillet", "uncooked pieces of chicken meat"),
    "egg": ("eggs in a carton", "a whole uncracked chicken egg"),
    "mushroom": ("mushroom", "fresh edible mushrooms"),
    "potato": ("potato", "whole unpeeled potatoes"),
    "tomato": ("tomato", "whole ripe tomatoes"),
    "onion": ("onion bulb", "whole red or yellow onions"),
    "tofu": ("tofu cubes", "white soybean curd block"),
}
FLOORS = {"owl_baseline": .15, "owl_food": .15, "owl_aggregate": .15, "yolo": .25}


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def read_rows(split):
    rows = json.loads((ROOT / "eval-quality-v2.json").read_text())
    old = json.loads((ROOT / "eval-v1.json").read_text())
    for key in ("path", "sha256", "source"):
        values = [row[key] for row in rows]
        if len(set(values)) != len(values) or set(values) & {row[key] for row in old}:
            raise ValueError(f"Repeated historical or new asset by {key}")
    groups = {name: {r["scene"] for r in rows if r["split"] == name}
              for name in ("calibration", "test")}
    if groups["calibration"] & groups["test"]:
        raise ValueError("Shared scenes")
    selected = [row for row in rows if row["split"] == split]
    for row in selected:
        if digest(Path(row["path"])) != row["sha256"] or not set(row["labels"]) <= PROMPTS.keys():
            raise ValueError(f"Invalid asset or labels: {row['path']}")
    return selected


def owl_scores(rows, names):
    import torch
    from PIL import Image
    from backend.app.vision.providers.owlvit import OwlViTRecognizer

    class Vocabulary:
        def get_all_prompts(self):
            return {key: [value] for key, value in PROMPTS.items()}

    torch.set_num_threads(2)
    start = time.perf_counter()
    model = OwlViTRecognizer(Vocabulary())
    load = time.perf_counter() - start
    result = {}
    for name in names:
        prompts = {
            "owl_baseline": [(v,) for v in PROMPTS.values()],
            "owl_food": [(FOOD[c][0],) for c in PROMPTS],
            "owl_aggregate": [(PROMPTS[c], *FOOD[c]) for c in PROMPTS],
        }[name]
        queries = [query for group in prompts for query in group]
        scores = []
        for row in rows:
            start = time.perf_counter()
            with Image.open(row["path"]) as image:
                inputs = model._processor(text=[queries], images=image.convert("RGB"), return_tensors="pt")
            with torch.inference_mode():
                outputs = model._model(**inputs)
                boxes = outputs.pred_boxes[0]
                lower = (boxes[:, :2] - boxes[:, 2:] / 2).clamp(0, 1)
                upper = (boxes[:, :2] + boxes[:, 2:] / 2).clamp(0, 1)
                valid = (upper > lower).all(dim=1)
                logits = outputs.logits[0, valid].reshape(-1, len(PROMPTS), len(prompts[0]))
                pooled = logits.amax(dim=2).sigmoid()
                if name != "owl_aggregate":
                    # Hugging Face object detection gives each position to its winning query.
                    winners = pooled.argmax(dim=1, keepdim=True)
                    pooled = torch.zeros_like(pooled).scatter_(1, winners, pooled.gather(1, winners))
                values = pooled.amax(dim=0).tolist() if len(pooled) else [0.] * len(PROMPTS)
            scores.append(dict(scores=dict(zip(PROMPTS, values)), seconds=time.perf_counter() - start))
        result[name] = dict(load_s=load, images=scores)
    return result


def yolo_scores(rows, path):
    from backend.app.vision.providers.yolo_world import YoloWorldRecognizer

    start = time.perf_counter()
    model = YoloWorldRecognizer(path, ROOT / "prompts-v1.json", threads=4)
    load = time.perf_counter() - start
    images = []
    for row in rows:
        result = model.recognize(Path(row["path"]))
        scores = dict.fromkeys(PROMPTS, 0.)
        for detection in result.detections:
            candidate = detection.candidates[0]
            key = candidate.ingredient_id
            scores[key] = max(scores[key], candidate.confidence)
        images.append(dict(scores=scores, seconds=result.inference_ms / 1000))
    return dict(load_s=load, images=images)


def assess(rows, evidence, thresholds, floor):
    accepted, review = [], []
    for image in evidence["images"]:
        scores = image["scores"]
        accepted.append({key for key, score in scores.items() if score >= thresholds[key]})
        review.append({key for key, score in scores.items()
                       if floor <= score < thresholds[key]})
    truth = [set(row["labels"]) for row in rows]
    report = metrics(truth, accepted, PROMPTS)
    for result in report["per_class"].values():
        result["support"] = result["tp"] + result["fn"]
    report["images_without_acceptance"] = sum(not ids for ids in accepted)
    report["images_with_review"] = sum(bool(ids) for ids in review)
    proposed = sum(len(a | r) for a, r in zip(accepted, review))
    report["rejected_candidate_fraction"] = sum(map(len, review)) / proposed if proposed else 0
    report["review_truth_hits"] = sum(len(t & r) for t, r in zip(truth, review))
    timings = sorted(image["seconds"] for image in evidence["images"][1:])
    report["load_s"] = evidence["load_s"]
    report["first_image_s"] = evidence["images"][0]["seconds"]
    report["warm_p50_s"] = timings[math.ceil(.50 * len(timings))-1]
    report["warm_p95_s"] = timings[math.ceil(.95 * len(timings))-1]
    report["images"] = [
        dict(path=row["path"], truth=sorted(t), accepted=sorted(a), review=sorted(r), **image)
        for row, t, a, r, image in zip(rows, truth, accepted, review, evidence["images"])
    ]
    return report


def calibrate(rows, evidence):
    # Three predetermined cutoffs per class. Reject unsupported/unreliable
    # classes from auto-acceptance, keeping above-floor proposals for review.
    for name, result in evidence.items():
        floor = FLOORS[name]
        grid = (.25, .35, .50) if name == "yolo" else (.20, .35, .50)
        trials = {cutoff: assess(rows, result, dict.fromkeys(PROMPTS, cutoff), floor)
                  for cutoff in grid}
        thresholds = {}
        for key in PROMPTS:
            choices = [(trial["per_class"][key]["f1"], cutoff)
                       for cutoff, trial in trials.items()
                       if trial["per_class"][key]["support"] >= 2
                       and trial["per_class"][key]["precision"] >= .85]
            thresholds[key] = max(choices)[1] if choices else 1.01
        result["thresholds"] = thresholds
        result["calibrated"] = assess(rows, result, thresholds, floor)
        result["reference"] = trials[.35]
        del result["images"]
    return evidence


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("split", choices=["calibration", "test"])
    parser.add_argument("--model", choices=["owl", "yolo"], required=True)
    parser.add_argument("--onnx", type=Path)
    parser.add_argument("--lock", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.model == "yolo" and not args.onnx:
        parser.error("--onnx is required for YOLO")
    if args.split == "test" and not args.lock:
        parser.error("--lock is required for held-out testing")
    rows = read_rows(args.split)
    manifest_sha = digest(ROOT / "eval-quality-v2.json")
    script_sha = digest(Path(__file__))
    weights_sha = digest(args.onnx) if args.onnx else None
    lock = json.loads(args.lock.read_text()) if args.lock else None
    if lock and (lock["manifest_sha256"], lock["script_sha256"], lock["onnx_sha256"]) != (
            manifest_sha, script_sha, weights_sha):
        raise ValueError("Inputs differ from calibration")
    variants = list(dict.fromkeys(["owl_baseline", lock["selected"]])) if lock else list(FLOORS)[:3]
    evidence = (owl_scores(rows, variants) if args.model == "owl"
                else {"yolo": yolo_scores(rows, args.onnx)})
    if args.split == "calibration":
        evidence = calibrate(rows, evidence)
        selected = max(evidence, key=lambda name: evidence[name]["calibrated"]["macro_f1"])
    else:
        selected = lock["selected"]
        for name, result in evidence.items():
            thresholds = lock["variants"][name]["thresholds"]
            result["thresholds"] = thresholds
            result["calibrated"] = assess(rows, result, thresholds, FLOORS[name])
            result["reference"] = assess(rows, result, dict.fromkeys(PROMPTS, .35), FLOORS[name])
            del result["images"]
    report = dict(split=args.split, selected=selected, manifest_sha256=manifest_sha,
                  script_sha256=script_sha, onnx_sha256=weights_sha, variants=evidence)
    args.output.write_text(json.dumps(report, indent=2) + "\n")


if __name__ == "__main__":
    main()
