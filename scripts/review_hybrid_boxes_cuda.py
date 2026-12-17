"""Generate resumable, review-only evidence for Open Images detection boxes."""
import argparse
from collections import defaultdict
import json
from pathlib import Path
import os
from time import perf_counter

import numpy as np
from PIL import Image

from scripts.pseudolabel_hybrid_ingredients import sha
from scripts.tier_hybrid_review import records


def run(args):
    import torch
    from pycocotools import mask as coco_mask
    from sam2.build_sam import build_sam2
    from sam2.sam2_image_predictor import SAM2ImagePredictor
    from transformers import AutoModelForZeroShotObjectDetection, AutoProcessor
    from backend.app.vision.runtime import load_provider

    if not torch.cuda.is_available():
        raise SystemExit("CUDA is required")
    os.environ["COOKWHAT_VISION_MANIFEST"] = str(args.beta.resolve())
    os.environ["COOKWHAT_VISION_THREADS"] = "2"
    torch.set_num_threads(2)
    if args.escalations:
        routed = {row["image_id"]: row for row in records(args.escalations)
                  if set(row["escalations"]) & {"dino_scene_review", "sam_box_review"}}
    else:
        routed = None
    beta = load_provider() if routed is None else None
    coco = json.loads((args.images / "_annotations.coco.json").read_text())
    names = {r["id"]: r["name"] for r in coco["categories"]}
    prompts = [name.replace("_", " ") for name in names.values() if name.isascii()]
    prompts.extend(["pineapple", "cucumber", "prepared meal", "illustration", "food packaging"])
    prompt = ". ".join(prompts) + "."
    need_dino = routed is None or any("dino_scene_review" in row["escalations"] for row in routed.values())
    need_sam = routed is None or any("sam_box_review" in row["escalations"] for row in routed.values())
    if need_dino:
        processor = AutoProcessor.from_pretrained(args.dino, local_files_only=True)
        dino = AutoModelForZeroShotObjectDetection.from_pretrained(
            args.dino, local_files_only=True).to("cuda").eval()
    if need_sam:
        sam = SAM2ImagePredictor(build_sam2("configs/sam2.1/sam2.1_hiera_t.yaml", str(args.sam),
                                           device="cuda", apply_postprocessing=False))
    by_image = defaultdict(list)
    for annotation in coco["annotations"]:
        by_image[annotation["image_id"]].append(annotation)
    artifacts = {"dino_revision": (args.dino / "revision.txt").read_text().strip(),
                 "sam_sha256": sha(args.sam), "siglip_policy_sha256": sha(args.beta)}
    precision = "amp_fp16" if args.fp16 else "fp32"
    done = set()
    for row in records(args.output):
        if row.get("precision", "fp32") != precision or row["artifacts"] != artifacts:
            raise ValueError("Existing evidence was created using different precision or artifacts")
        if (row.get("escalations") is None) != (routed is None):
            raise ValueError("Existing evidence was produced using another review workflow")
        done.add(row["image_sha256"])
    ordered = sorted(coco["images"], key=lambda row: row["sha256"])
    if args.ids:
        ids = set(args.ids.read_text().split())
        ordered = [row for row in ordered if row["source_id"] in ids]
        if len(ordered) != len(ids):
            raise ValueError("Sample contains unknown image IDs")
    if routed is not None:
        ordered = [row for row in ordered if row["source_id"] in routed]
    if args.limit:
        ordered = ordered[:args.limit]
    with args.output.open("a", buffering=1) as stream, torch.inference_mode():
        for image in ordered:
            if image["sha256"] in done:
                continue
            route = routed[image["source_id"]] if routed is not None else None
            if route and route["image_sha256"] != image["sha256"]:
                raise ValueError(f'Escalation manifest digest mismatch: {image["source_id"]}')
            started = perf_counter()
            dino_seconds = sam_seconds = crop_seconds = 0.0
            with Image.open(args.images / image["file_name"]) as original:
                pixels = original.convert("RGB")
                width, height = pixels.size
                if (width, height) != (image["width"], image["height"]):
                    raise ValueError(f'Unexpected dimensions for {image["file_name"]}')
                candidates = []
                if route is None or "dino_scene_review" in route["escalations"]:
                    stage = perf_counter()
                    inp = processor(images=pixels, text=prompt, return_tensors="pt").to("cuda")
                    with torch.autocast(device_type="cuda", dtype=torch.float16, enabled=args.fp16):
                        predictions = dino(**inp)
                    result = processor.post_process_grounded_object_detection(
                        predictions, inp.input_ids, threshold=.30, text_threshold=.28,
                        target_sizes=[(height, width)])[0]
                    candidates = [
                        {"bbox_xyxy": box.tolist(), "phrase": label, "score": float(score)}
                        for box, label, score in zip(
                            result["boxes"].cpu(), result["text_labels"], result["scores"].cpu(), strict=True)
                    ]
                    dino_seconds = perf_counter() - stage
                labels = by_image[image["id"]]
                evidence = []
                quick = {box["upstream_box_id"]: box["candidates"]
                         for box in route["upstream_box_evidence"]} if route else {}
                if route is None or "sam_box_review" in route["escalations"]:
                    stage = perf_counter()
                    with torch.autocast(device_type="cuda", dtype=torch.float16, enabled=args.fp16):
                        sam.set_image(np.array(pixels))
                    torch.cuda.synchronize()
                    sam_seconds += perf_counter() - stage
                    for start in range(0, len(labels), 8):
                        batch = labels[start:start + 8]
                        coords = np.array([[x, y, x + w, y + h] for x, y, w, h in (a["bbox"] for a in batch)])
                        stage = perf_counter()
                        with torch.autocast(device_type="cuda", dtype=torch.float16, enabled=args.fp16):
                            masks, quality, _ = sam.predict(box=coords, multimask_output=False)
                        sam_seconds += perf_counter() - stage
                        masks = masks.reshape(len(batch), height, width)
                        for annotation, box, mask, score in zip(batch, coords, masks, np.asarray(quality).flat, strict=True):
                            encoded = coco_mask.encode(np.asfortranarray(mask.astype(np.uint8)))
                            encoded["counts"] = encoded["counts"].decode("ascii")
                            stage = perf_counter()
                            evidence.append({"upstream_box_id": annotation["id"],
                                             "canonical_id": names[annotation["category_id"]],
                                             "sam_score": float(score), "mask_rle": encoded,
                                             "siglip_candidates": beta.recognize_with_progress(
                                                 pixels.crop(tuple(box)), lambda _: None, lambda: False)
                                                 if beta is not None else quick.get(annotation["id"], [])})
                            crop_seconds += perf_counter() - stage
            stream.write(json.dumps({"image_id": image["source_id"], "image_sha256": image["sha256"],
                                     "artifacts": artifacts, "dino_candidates": candidates,
                                     "upstream_box_evidence": evidence,
                                     "timing": {"total": perf_counter() - started, "dino": dino_seconds,
                                                "sam": sam_seconds, "crop": crop_seconds},
                                     "escalations": route["escalations"] if route else None,
                                     "precision": precision,
                                     "cuda_peak_allocated_mib": torch.cuda.max_memory_allocated() // 2**20,
                                     "label_origin": "model_pseudolabel",
                                     "eligible_for_train": False, "eligible_for_test": False},
                                    ensure_ascii=False) + "\n")
            stream.flush()
            os.fsync(stream.fileno())
            if image["id"] % 20 == 0:
                print(image["source_id"], len(candidates), len(evidence), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("images", "dino", "sam", "beta", "output"):
        parser.add_argument(name, type=Path)
    parser.add_argument("--limit", type=int)
    parser.add_argument("--ids", type=Path)
    parser.add_argument("--escalations", type=Path, help="Tier evidence manifest; run only requested GPU stages")
    parser.add_argument("--fp16", action="store_true", help="Experimental CUDA autocast")
    run(parser.parse_args())
