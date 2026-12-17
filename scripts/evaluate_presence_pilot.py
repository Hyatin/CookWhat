"""Compare presence models on Phase C's unchanged 10-class diagnostic split."""
import argparse
import base64
import hashlib
import io
import json
import math
import resource
import sys
import time
from pathlib import Path

import httpx
import numpy as np
from PIL import Image, ImageOps

from calibrate_open_vocab import FOOD, read_rows
from evaluate_open_vocab import metrics

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from backend.app.vision.providers.siglip2 import SiglipVision, encode_prompts, session

CLASSES = tuple(FOOD)
ALIASES = ("bell pepper", "broccoli", "carrot", "chicken meat", "egg", "mushroom",
           "potato", "tomato", "onion", "tofu")


def smol_scores(client, image):
    image.thumbnail((384, 384))
    with io.BytesIO() as raw:
        image.save(raw, "JPEG")
        encoded = base64.b64encode(raw.getbuffer()).decode()
    response = client.post("/v1/chat/completions", json={
        "messages": [{"role": "user", "content": [
            {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," + encoded}},
            {"type": "text", "text": "Which of these raw ingredients are visible? "
             + ", ".join(ALIASES) + ". Return only exact names separated by commas, or none."},
        ]}],
        "max_tokens": 40, "temperature": 0, "cache_prompt": False,
    })
    response.raise_for_status()
    reply = response.json()["choices"][0]["message"]["content"]
    names = {name.strip().lower().strip(".") for name in reply.split(",")}
    return dict(zip(CLASSES, (float(alias in names) for alias in ALIASES))), reply


def calibrate(rows, images, mode):
    selected = {}
    for key in CLASSES:
        labels = [key in row["labels"] for row in rows]
        scores = [item["scores"][mode][key] for item in images]
        best = (0, None)
        for threshold in sorted(set(scores), reverse=True):
            if threshold <= 0 or sum(labels) < 2:
                continue
            tp = sum(actual and score >= threshold for actual, score in zip(labels, scores))
            predicted = sum(score >= threshold for score in scores)
            f1 = 2 * tp / (predicted + sum(labels))
            if tp / predicted >= .90 and f1 > best[0]:
                best = (f1, threshold)
        selected[key] = best[1]
    return selected


def report(rows, images, mode, thresholds):
    truths = [set(row["labels"]) for row in rows]
    predictions = [
        {key for key, threshold in thresholds.items()
         if threshold is not None and image["scores"][mode][key] >= threshold}
        for image in images
    ]
    return metrics(truths, predictions, CLASSES)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("model", choices=["siglip2", "smol"])
    parser.add_argument("split", choices=["calibration", "test"])
    parser.add_argument("--assets", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--lock", type=Path)
    parser.add_argument("--vision", default="vision-fp32.onnx")
    parser.add_argument("--threads", type=int, default=2)
    parser.add_argument("--mmproj", default="mmproj.gguf")
    parser.add_argument("--smol-port", type=int, default=18294)
    args = parser.parse_args()
    modes = ("whole", "crops") if args.model == "siglip2" else ("presence",)
    filenames = [args.vision, "text.onnx", "tokenizer.json"] if args.model == "siglip2" else ["smol.gguf", args.mmproj]
    weights = {}
    for name in filenames:
        with (args.assets / name).open("rb") as file:
            weights[name] = hashlib.file_digest(file, "sha256").hexdigest()
    lock = json.loads(args.lock.read_text()) if args.lock else None
    if args.split == "test" and (not lock or lock["split"] != "calibration"
                                 or lock["weights"] != weights or lock["model"] != args.model):
        parser.error("Held-out evaluation requires a matching calibration report")

    rows = read_rows(args.split)
    start = time.perf_counter()
    if args.model == "siglip2":
        prompts = [f"a photo of {description}" for descriptions in FOOD.values() for description in descriptions]
        vectors = encode_prompts(session(args.assets / "text.onnx", args.threads), args.assets / "tokenizer.json", prompts)
        model = SiglipVision(args.assets / args.vision, vectors, args.threads)
        client = None
    else:
        client = httpx.Client(base_url=f"http://127.0.0.1:{args.smol_port}", timeout=90, trust_env=False)
        client.get("/health").raise_for_status()
    load = time.perf_counter() - start
    images = []
    try:
        for row in rows:
            start = time.perf_counter()
            with Image.open(row["path"]) as raw:
                image = ImageOps.exif_transpose(raw).convert("RGB")
                image.thumbnail((1024, 1024))
            preprocessed = time.perf_counter()
            scores, times = {}, {}
            reply = None
            if client:
                scores["presence"], reply = smol_scores(client, image)
                times["presence"] = time.perf_counter() - preprocessed
            else:
                whole = model.scores(image).reshape(len(CLASSES), -1).max(axis=1)
                scores["whole"] = dict(zip(CLASSES, whole.astype(float)))
                times["whole"] = time.perf_counter() - preprocessed
                width, height = image.size
                left = model.scores(image.crop((0, 0, width * 3 // 4, height)))
                right = model.scores(image.crop((width // 4, 0, width, height)))
                pooled = np.maximum(whole, np.maximum(left, right).reshape(len(CLASSES), -1).max(axis=1))
                scores["crops"] = dict(zip(CLASSES, pooled.astype(float)))
                times["crops"] = time.perf_counter() - preprocessed
            images.append(dict(path=row["path"], truth=row["labels"], scores=scores, response=reply,
                               inference_s=times, preprocess_s=preprocessed - start))
            print(row["path"], times, flush=True)
    finally:
        if client:
            client.close()
    thresholds = lock["thresholds"] if lock else {
        mode: calibrate(rows, images, mode) if args.model == "siglip2" else dict.fromkeys(CLASSES, 1)
        for mode in modes
    }
    results = {mode: report(rows, images, mode, thresholds[mode]) for mode in modes}
    p95 = {mode: sorted(i["inference_s"][mode] for i in images[1:])[math.ceil(.95 * (len(images) - 1)) - 1]
           for mode in modes}
    args.output.write_text(json.dumps(dict(model=args.model, split=args.split, weights=weights,
                                          load_s=load, warm_p95_s=p95, thresholds=thresholds,
                                          rss_kib=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
                                          metrics=results, images=images), indent=2) + "\n")


if __name__ == "__main__":
    main()
