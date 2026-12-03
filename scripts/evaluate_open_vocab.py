"""Offline CookWhat presence benchmark with immutable input hashes."""
import argparse
import hashlib
import json
from pathlib import Path
import resource
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def metrics(truths, predictions, classes):
    def summary(tp, fp, fn):
        precision = tp / (tp + fp) if tp + fp else 0
        recall = tp / (tp + fn) if tp + fn else 0
        return dict(tp=tp, fp=fp, fn=fn, precision=precision, recall=recall,
                    f1=2 * tp / (2 * tp + fp + fn) if tp + fp + fn else 0)
    per_class = {c: summary(sum(c in t and c in p for t,p in zip(truths,predictions)),
                            sum(c not in t and c in p for t,p in zip(truths,predictions)),
                            sum(c in t and c not in p for t,p in zip(truths,predictions)))
                 for c in classes}
    return dict(micro=summary(*(sum(x[key] for x in per_class.values()) for key in ("tp","fp","fn"))),
                macro_f1=sum(x["f1"] for x in per_class.values())/len(classes),
                per_class=per_class, negatives=sum(not t for t in truths),
                false_positive_images=sum(not t and bool(p) for t,p in zip(truths,predictions)),
                multi=sum(len(t)>1 for t in truths),
                multi_exact=sum(len(t)>1 and t==p for t,p in zip(truths,predictions)))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--split", choices=["calibration", "frozen"], default="frozen")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--onnx", type=Path)
    parser.add_argument("--threads", type=int, choices=[2, 4], default=2)
    parser.add_argument("--threshold", type=float)
    args = parser.parse_args()
    score_min = args.threshold if args.threshold is not None else (.25 if args.onnx else .35)
    if not (.25 if args.onnx else .15) <= score_min <= 1:
        parser.error("Threshold must respect the model output floor and be at most 1")
    root = Path("data/vision/open_vocab")
    prompts = json.loads((root/"prompts-v1.json").read_text())
    manifest_path = root/"eval-v1.json"
    manifest = json.loads(manifest_path.read_text())
    rows = [r for r in manifest if r["split"] == args.split]
    for r in rows:
        if hashlib.sha256(Path(r["path"]).read_bytes()).hexdigest() != r["sha256"]:
            raise ValueError(f'Asset hash mismatch: {r["path"]}')
        if not set(r["labels"]) <= prompts.keys():
            raise ValueError("Unknown truth ID")
    start = time.perf_counter()
    if args.onnx:
        from backend.app.vision.providers.yolo_world import YoloWorldRecognizer
        recognizer = YoloWorldRecognizer(args.onnx, root/"prompts-v1.json", threads=args.threads)
        weights = args.onnx
    else:
        from backend.app.vision.providers.owlvit import OwlViTRecognizer
        from huggingface_hub.constants import HF_HUB_CACHE
        class Vocabulary:
            def get_all_prompts(self):
                return {k:[v] for k,v in prompts.items()}
        recognizer = OwlViTRecognizer(Vocabulary())
        weights = Path(HF_HUB_CACHE)/"models--google--owlvit-base-patch32/snapshots"/recognizer.HF_REVISION/"model.safetensors"
    load = time.perf_counter()-start
    timings, predictions, truths = [], [], []
    for row in rows:
        start = time.perf_counter()
        detections = recognizer.recognize(Path(row["path"])).detections
        predicted = {c.ingredient_id for d in detections for c in d.candidates if c.confidence >= score_min}
        timings.append(time.perf_counter()-start)
        predictions.append(predicted)
        truths.append(set(row["labels"]))
        print(row["path"], round(timings[-1],2), sorted(predicted), flush=True)
    ordered=sorted(timings[1:])
    import math
    report=dict(model=recognizer.model_id, split=args.split, threshold=score_min, onnx_threads=args.threads if args.onnx else None, count=len(rows),
                manifest_sha256=hashlib.sha256(manifest_path.read_bytes()).hexdigest(),
                load_s=load, first_image_s=timings[0], cold_load_plus_first_s=load+timings[0],
                warm_p50_s=ordered[math.ceil(.50*len(ordered))-1],
                warm_p95_s=ordered[math.ceil(.95*len(ordered))-1],
                peak_rss_kib=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
                model_bytes=weights.stat().st_size,
                metrics=metrics(truths,predictions,prompts),
                images=[dict(path=r["path"],truth=sorted(t),prediction=sorted(p),seconds=s)
                        for r,t,p,s in zip(rows,truths,predictions,timings)])
    args.output.write_text(json.dumps(report,indent=2)+"\n")


if __name__ == "__main__":
    main()
