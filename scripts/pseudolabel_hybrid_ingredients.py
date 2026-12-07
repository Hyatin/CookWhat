"""Generate review-only DINO/SAM2 boxes with frozen SigLIP crop evidence."""
import argparse
import hashlib
import json
import os
from pathlib import Path
from time import perf_counter

import numpy as np
from PIL import Image


def sha(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def distinct_proposals(boxes, logits, phrases):
    """Deduplicate highly overlapping hypotheses for the same phrase before SAM and crop scoring."""
    selected = []
    for index in np.argsort(-logits):
        x1,y1,w,h = boxes[index]
        left, top = x1-w/2,y1-h/2
        if w <= 0 or h <= 0:
            continue
        duplicate = False
        for prior in selected:
            if phrases[index] != phrases[prior]:
                continue
            x,y,v,u = boxes[prior]
            overlap = max(0,min(left+w,x+v/2)-max(left,x-v/2))*max(0,min(top+h,y+u/2)-max(top,y-u/2))
            if overlap/(w*h+v*u-overlap) >= .65:
                duplicate = True
                break
        if not duplicate:
            selected.append(index)
        if len(selected)==16:
            break
    return selected


def generate(args):
    import torch
    from groundingdino.util.inference import load_image, load_model, predict
    import groundingdino.config
    from pycocotools import mask as coco_mask
    from sam2.build_sam import build_sam2
    from sam2.sam2_image_predictor import SAM2ImagePredictor
    from backend.app.vision.runtime import load_provider

    os.environ["COOKWHAT_VISION_MANIFEST"] = str(args.beta.resolve())
    os.environ["COOKWHAT_VISION_THREADS"] = "2"
    torch.set_num_threads(2)
    if args.device == "cuda" and not torch.cuda.is_available():
        raise SystemExit("CUDA is unavailable")
    beta = load_provider()
    model = load_model(str(Path(groundingdino.config.__file__).parent / "GroundingDINO_SwinT_OGC.py"),
                       str(args.dino), device=args.device)
    sam = SAM2ImagePredictor(build_sam2("configs/sam2.1/sam2.1_hiera_t.yaml", str(args.sam),
                                       device=args.device, apply_postprocessing=False))
    artifact = {"groundingdino":sha(args.dino),"sam2.1":sha(args.sam),"siglip_policy":sha(args.beta)}
    already = {r["image_sha256"] for r in map(json.loads,args.output.open())} if args.output.exists() else set()
    with args.output.open("a",buffering=1) as stream:
        for path in args.images:
            image_sha = sha(path)
            if image_sha in already:
                continue
            start = perf_counter()
            pixels, tensor = load_image(str(path))
            height, width = pixels.shape[:2]
            boxes, logits, phrases = predict(model=model,image=tensor,caption=args.prompts,
                                             box_threshold=.25,text_threshold=.25,device=args.device)
            candidates = []
            boxes = boxes.cpu().numpy()
            indexes = distinct_proposals(boxes, logits.cpu().numpy(), phrases)
            boxes = boxes[indexes]
            if len(boxes):
                center,size = boxes[:,:2],boxes[:,2:]
                corners = np.clip(np.concatenate([center-size/2,center+size/2],axis=1),0,1)
                corners *= np.array([width,height,width,height])
                sam.set_image(pixels)
                masks, quality, _ = sam.predict(box=corners,multimask_output=False)
                masks = masks.reshape(len(boxes),height,width)
                quality = np.asarray(quality).reshape(len(boxes))
                for i,(rect,position) in enumerate(zip(corners,indexes,strict=True)):
                    x1,y1,x2,y2 = map(int,rect)
                    if x2<=x1 or y2<=y1:
                        continue
                    with Image.fromarray(pixels[y1:y2,x1:x2]) as crop:
                        labels = beta.recognize_with_progress(crop,lambda _:None,lambda:False)
                    segmentation = coco_mask.encode(np.asfortranarray(masks[i].astype(np.uint8)))
                    segmentation["counts"] = segmentation["counts"].decode("ascii")
                    raw = phrases[int(position)]
                    expected = {"tomato":"tomato","potato":"potato","carrot":"carrot","onion":"onion",
                                "bell pepper":"bell_pepper","cucumber":"黄瓜","garlic":"garlic","eggplant":"eggplant"}
                    agrees = any(x["id"]==expected.get(raw) for x in labels)
                    candidates.append({"box_xyxy":rect.tolist(),"phrase":raw,"dino_score":float(logits[position]),
                                       "sam_score":float(quality[i]),"sam_mask_rle":segmentation,
                                       "siglip_candidates":labels,"review_priority":"standard" if agrees else "high",
                                       "label_origin":"model_pseudolabel","accepted":False})
            stream.write(json.dumps({"image":str(path),"image_sha256":image_sha,"artifact_sha256":artifact,
                                     "candidates":candidates,"elapsed_ms":round((perf_counter()-start)*1000),
                                     "eligible_for_test":False},ensure_ascii=False)+"\n")
            print(path.name,len(candidates),flush=True)


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    for name in ("dino","sam","beta","output"):
        parser.add_argument(name,type=Path)
    parser.add_argument("images",type=Path,nargs="+")
    parser.add_argument("--prompts",default="tomato. potato. carrot. onion. bell pepper. cucumber. garlic. eggplant.")
    parser.add_argument("--device",choices=("cpu","cuda"),default="cuda")
    generate(parser.parse_args())
