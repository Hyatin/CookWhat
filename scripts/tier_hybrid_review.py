"""Screen upstream detection boxes with batched, review-only crop evidence."""
import argparse
from collections import Counter, defaultdict
import hashlib
from io import BytesIO
import json
import os
from pathlib import Path
from time import perf_counter

import numpy as np
from PIL import Image

from backend.app.vision.providers.presence_policy import recommendations
from backend.app.vision.providers.siglip2 import unit_vectors


def records(path):
    """Reject partial records and duplicate identities before resuming append."""
    seen = set()
    if not path.exists():
        return
    with path.open("rb") as stream:
        for index, line in enumerate(stream, 1):
            if not line.endswith(b"\n"):
                raise ValueError(f"{path}:{index}: incomplete record; preserve the original before recovery")
            row = json.loads(line)
            digest = row["image_sha256"]
            if digest in seen or len(digest) != 64:
                raise ValueError(f"{path}:{index}: invalid or repeated digest")
            seen.add(digest)
            yield row


def encode(model, crops, size):
    fixed = model.get_inputs()[0].shape[0]
    if isinstance(fixed, int):
        size = min(size, fixed)
    for start in range(0, len(crops), size):
        batch = crops[start:start + size]
        if isinstance(fixed, int) and len(batch) < fixed:
            batch = [*batch, *([batch[-1]] * (fixed - len(batch)))]
        pixels = np.ascontiguousarray(np.stack(batch).transpose(0, 3, 1, 2))
        features = model.run(["pooler_output"], {"pixel_values": pixels})[0]
        yield from unit_vectors(features)[:min(size, len(crops) - start)]


def screen(args):
    from backend.app.vision.runtime import load_provider

    start = perf_counter()
    os.environ["COOKWHAT_VISION_MANIFEST"] = str(args.beta.resolve())
    os.environ["COOKWHAT_VISION_THREADS"] = str(args.threads)
    policy = load_provider()
    model = policy.encoder.model
    coco = json.loads((args.images / "_annotations.coco.json").read_text())
    classes = {row["id"]: row["name"] for row in coco["categories"]}
    by_image = defaultdict(list)
    for box in coco["annotations"]:
        by_image[box["image_id"]].append(box)
    known = list(records(args.output))
    artifact = hashlib.sha256(args.beta.read_bytes()).hexdigest()
    if any(row.get("policy_sha256") != artifact for row in known):
        raise ValueError("Existing evidence was created using another policy")
    done = {row["image_sha256"] for row in known}
    ordered = sorted(coco["images"], key=lambda row: row["sha256"])
    if args.ids:
        ids = set(args.ids.read_text().split())
        ordered = [row for row in ordered if row["source_id"] in ids]
        if len(ordered) != len(ids):
            raise ValueError("Sample contains unknown image IDs")
    queued = [row for row in ordered if row["sha256"] not in done]
    counts = Counter()
    read_seconds = infer_seconds = 0.0
    with args.output.open("a", buffering=1) as stream:
        for image in queued:
            tick = perf_counter()
            file = args.images / image["file_name"]
            source = file.read_bytes()
            if hashlib.sha256(source).hexdigest() != image["sha256"]:
                raise ValueError(f"Image hash mismatch: {file}")

            boxes = by_image[image["id"]]
            crops = {}
            with Image.open(BytesIO(source)) as original:
                pixels = original.convert("RGB")
                width, height = pixels.size
                if (width, height) != (image["width"], image["height"]):
                    raise ValueError(f"Image dimensions changed: {file}")
                for box in boxes:
                    x, y, w, h = box["bbox"]
                    rect = (round(x), round(y), round(x + w), round(y + h))
                    key = (image["id"], box["id"])
                    if 0 <= rect[0] < rect[2] <= width and 0 <= rect[1] < rect[3] <= height:
                        crops[key] = rect
                tensors = []
                for rect in dict.fromkeys(crops.values()):
                    with pixels.crop(rect) as crop:
                        tensors.append(np.asarray(crop.resize((224, 224), Image.Resampling.BICUBIC),
                                                  dtype=np.float32) / 127.5 - 1)
            read_seconds += perf_counter() - tick
            tick = perf_counter()
            scores = {rect: policy.scorers(vector) for rect, vector in
                      zip(dict.fromkeys(crops.values()), encode(model, tensors, args.batch), strict=True)}
            infer_seconds += perf_counter() - tick
            reasons = set()
            evidence = []
            for box in boxes:
                name = classes[box["category_id"]]
                rect = crops.get((image["id"], box["id"]))
                candidates = recommendations(scores[rect], policy.high, policy.review, policy.classes) if rect else []
                if not rect or min(box["bbox"][2:]) < 32 or box["area"] < .015 * width * height:
                    reasons.add("geometry_requires_review")
                if name not in policy.classes:
                    reasons.add("class_outside_crop_head")
                elif not any(c["id"] == name and c["tier"] == "high" for c in candidates):
                    reasons.add("crop_identity_not_corroborated")
                if any(c["id"] != name for c in candidates):
                    reasons.add("crop_class_conflict")
                evidence.append({"upstream_box_id": box["id"], "canonical_id": name, "candidates": candidates})
            if len(boxes) > 8:
                reasons.add("dense_scene")
            if len({item["canonical_id"] for item in evidence}) > 1:
                reasons.add("multi_class_scene")
            tier = "difficult" if reasons else "standard_visual_review"
            escalations = []
            if reasons & {"crop_class_conflict", "multi_class_scene", "dense_scene"}:
                escalations.append("dino_scene_review")
            if "geometry_requires_review" in reasons:
                escalations.append("sam_box_review")
            if reasons & {"class_outside_crop_head", "crop_identity_not_corroborated"}:
                escalations.append("manual_identity_review")
            counts.update(escalations)
            counts[tier] += 1
            counts.update(reasons)
            stream.write(json.dumps({"image_id": image["source_id"], "image_sha256": image["sha256"],
                                     "policy_sha256": artifact, "tier": tier, "reasons": sorted(reasons),
                                     "escalations": escalations,
                                     "upstream_box_evidence": evidence, "label_origin": "model_pseudolabel",
                                     "eligible_for_train": False, "eligible_for_test": False},
                                    ensure_ascii=False) + "\n")
            stream.flush()
            os.fsync(stream.fileno())
    print(json.dumps({"counts": counts, "images": len(queued), "seconds": perf_counter() - start,
                      "read_preprocess_seconds": read_seconds, "crop_inference_seconds": infer_seconds,
                      "onnx_input_shape": model.get_inputs()[0].shape}, ensure_ascii=False))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("images", "beta", "output"):
        parser.add_argument(name, type=Path)
    parser.add_argument("--ids", type=Path)
    parser.add_argument("--batch", type=int, default=8)
    parser.add_argument("--threads", type=int, default=4)
    args = parser.parse_args()
    if args.batch < 1 or args.threads < 1:
        parser.error("batch and threads must be positive")
    screen(args)
