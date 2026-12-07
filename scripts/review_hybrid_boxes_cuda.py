"""Generate resumable, review-only evidence for Open Images detection boxes."""
import argparse
from collections import defaultdict
import json
from pathlib import Path
import os

import numpy as np
from PIL import Image

from scripts.pseudolabel_hybrid_ingredients import sha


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
    beta = load_provider()
    coco = json.loads((args.images / "_annotations.coco.json").read_text())
    names = {r["id"]: r["name"] for r in coco["categories"]}
    prompts = [name.replace("_", " ") for name in names.values() if name.isascii()]
    prompts.extend(["pineapple", "cucumber", "prepared meal", "illustration", "food packaging"])
    prompt = ". ".join(prompts) + "."
    processor = AutoProcessor.from_pretrained(args.dino, local_files_only=True)
    dino = AutoModelForZeroShotObjectDetection.from_pretrained(args.dino, local_files_only=True).to("cuda").eval()
    sam = SAM2ImagePredictor(build_sam2("configs/sam2.1/sam2.1_hiera_t.yaml", str(args.sam),
                                       device="cuda", apply_postprocessing=False))
    by_image = defaultdict(list)
    for annotation in coco["annotations"]:
        by_image[annotation["image_id"]].append(annotation)
    artifacts = {"dino_revision": (args.dino / "revision.txt").read_text().strip(),
                 "sam_sha256": sha(args.sam), "siglip_policy_sha256": sha(args.beta)}
    done = set()
    if args.output.exists():
        with args.output.open() as stream:
            done = {json.loads(line)["image_sha256"] for line in stream}
    ordered = sorted(coco["images"], key=lambda row: row["sha256"])
    if args.limit:
        ordered = ordered[:args.limit]
    with args.output.open("a", buffering=1) as stream, torch.inference_mode():
        for image in ordered:
            if image["sha256"] in done:
                continue
            with Image.open(args.images / image["file_name"]) as original:
                pixels = original.convert("RGB")
                width, height = pixels.size
                if (width, height) != (image["width"], image["height"]):
                    raise ValueError(f'Unexpected dimensions for {image["file_name"]}')
                inp = processor(images=pixels, text=prompt, return_tensors="pt").to("cuda")
                result = processor.post_process_grounded_object_detection(
                    dino(**inp), inp.input_ids, threshold=.30, text_threshold=.28,
                    target_sizes=[(height, width)])[0]
                candidates = [
                    {"bbox_xyxy": box.tolist(), "phrase": label, "score": float(score)}
                    for box, label, score in zip(
                        result["boxes"].cpu(), result["text_labels"], result["scores"].cpu(), strict=True)
                ]
                labels = by_image[image["id"]]
                sam.set_image(np.asarray(pixels))
                evidence = []
                for start in range(0, len(labels), 8):
                    batch = labels[start:start + 8]
                    coords = np.array([[x, y, x + w, y + h] for x, y, w, h in (a["bbox"] for a in batch)])
                    masks, quality, _ = sam.predict(box=coords, multimask_output=False)
                    masks = masks.reshape(len(batch), height, width)
                    for annotation, box, mask, score in zip(batch, coords, masks, np.asarray(quality).flat, strict=True):
                        encoded = coco_mask.encode(np.asfortranarray(mask.astype(np.uint8)))
                        encoded["counts"] = encoded["counts"].decode("ascii")
                        evidence.append({"upstream_box_id": annotation["id"],
                                         "canonical_id": names[annotation["category_id"]],
                                         "sam_score": float(score), "mask_rle": encoded,
                                         "siglip_candidates": beta.recognize_with_progress(
                                             pixels.crop(tuple(box)), lambda _: None, lambda: False)})
            stream.write(json.dumps({"image_id": image["source_id"], "image_sha256": image["sha256"],
                                     "artifacts": artifacts, "dino_candidates": candidates,
                                     "upstream_box_evidence": evidence, "label_origin": "model_pseudolabel",
                                     "eligible_for_train": False, "eligible_for_test": False},
                                    ensure_ascii=False) + "\n")
            if stream.tell() and image["id"] % 20 == 0:
                print(image["source_id"], len(candidates), len(evidence), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("images", "dino", "sam", "beta", "output"):
        parser.add_argument(name, type=Path)
    parser.add_argument("--limit", type=int)
    run(parser.parse_args())
