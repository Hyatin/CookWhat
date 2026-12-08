"""Measure native-size whole-scene inference for two pretrained architecture candidates."""
import argparse
import hashlib
import json
from pathlib import Path
from statistics import median
import math
from time import perf_counter

from PIL import Image, ImageOps
import torch
from transformers import AutoImageProcessor, AutoModelForObjectDetection


def run(weights, roster, output, device):
    started=perf_counter()
    torch.set_num_threads(2)
    processor=AutoImageProcessor.from_pretrained(weights,local_files_only=True)
    model=AutoModelForObjectDetection.from_pretrained(weights,local_files_only=True).to(device).eval()
    loaded=perf_counter()-started
    records=[]
    with torch.inference_mode(),roster.open() as stream, output.with_suffix(".jsonl").open("w",buffering=1) as journal:
        for record in map(json.loads,stream):
            path=roster.parent/record["path"]
            if hashlib.sha256(path.read_bytes()).hexdigest()!=record["sha256"]:
                raise ValueError(f"{path}: image hash mismatch")
            start=perf_counter()
            with Image.open(path) as raw:
                image=ImageOps.exif_transpose(raw).convert("RGB")
                inputs=processor(images=image,return_tensors="pt").to(device)
            prediction=model(**inputs)
            found=processor.post_process_object_detection(prediction,threshold=.35,
                target_sizes=[(image.height,image.width)])[0]
            detections=[{"name":model.config.id2label[int(key)],"confidence":float(score),"box":box.tolist()}
                        for key,score,box in zip(found["labels"].cpu(),found["scores"].cpu(),found["boxes"].cpu(),strict=True)]
            records.append({"id":record["id"],"sha256":record["sha256"],"seconds":perf_counter()-start,
                            "input_shape":list(inputs["pixel_values"].shape),
                            "logits_shape":list(prediction.logits.shape),"detections":detections})
            journal.write(json.dumps(records[-1])+"\n")
    with output.open("w") as stream:
        json.dump({"architecture":model.__class__.__name__,"images":len(records),
                   "native_input_size":[list(x) for x in sorted({tuple(r["input_shape"][-2:]) for r in records})],"score_threshold":.35,
                   "parameters":sum(x.numel() for x in model.parameters()),
                   "device":device,"load_seconds":loaded,
                   "p50_seconds":median(x["seconds"] for x in records),
                   "p95_seconds":sorted(x["seconds"] for x in records)[math.ceil(.95*len(records))-1],
                   "cuda_peak_reserved_mib":torch.cuda.max_memory_reserved()/2**20 if device=="cuda" else None,"per_image":records},
                  stream,indent=2)


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    for name in ("weights","roster","output"):
        p.add_argument(name,type=Path)
    p.add_argument("--device",choices=("cpu","cuda"),default="cuda")
    a=p.parse_args()
    run(a.weights,a.roster,a.output,a.device)
