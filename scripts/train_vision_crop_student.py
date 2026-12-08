"""Fit review-only classification heads on signed Gold and partial Silver crops."""
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
from time import perf_counter

import numpy as np
from PIL import Image, ImageOps

from backend.app.vision.providers.siglip2 import SiglipVision


def sha(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def regions(image):
    yield image, "whole"
    w, h = image.size
    for top in (0, h * 3 // 8):
        for left in (0, w * 3 // 8):
            yield image.crop((left, top, left + w * 5 // 8, top + h * 5 // 8)), "region"


def train(args):
    import onnxruntime as ort
    import torch

    if not torch.cuda.is_available():
        raise ValueError("CUDA is required for the controlled student fit")
    ort.preload_dlls()
    encoder = SiglipVision(args.encoder, providers=(("CUDAExecutionProvider", {"use_tf32":"0"}), "CPUExecutionProvider"))
    if encoder.model.get_providers()[0] != "CUDAExecutionProvider":
        raise RuntimeError("Embedding provider did not load CUDA")
    weight_digest = sha(args.encoder)
    manifest_digest = sha(args.manifest)
    records = [json.loads(line) for line in args.manifest.open()]
    groups = {}
    seen = set()
    embeddings, identities, partitions, tiers = [], [], [], []
    for row in records:
        if row["image_id"] in seen or groups.setdefault(row["group"],row["split"])!=row["split"]:
            raise ValueError("Repeated image or cross-split group")
        seen.add(row["image_id"])
        path = args.images / (row["image_id"] + ".jpg")
        if sha(path) != row["sha256"]:
            raise ValueError(f"Image changed: {path}")
        with Image.open(path) as original:
            image = original.convert("RGB")
            for box in row["boxes"]:
                x,y,w,h = box["bbox"]
                if not (0<=x<x+w<=image.width and 0<=y<y+h<=image.height):
                    raise ValueError(f"Invalid confirmed crop: {path}")
                embeddings.append(encoder.embedding(image.crop((x,y,x+w,y+h))))
                identities.append(box["ingredient_id"])
                partitions.append(row["split"])
                tiers.append(row["grade"])
    X=np.stack(embeddings)
    rng=20261208
    args.output.mkdir(parents=True,exist_ok=True)
    reports={}
    for exp, classes in {"E0":["bread","carrot"],"E1":["bread","carrot","tomato"]}.items():
        mask=[i for i,(name,split,tier) in enumerate(zip(identities,partitions,tiers,strict=True))
              if split=="train" and name in classes and (exp=="E1" or tier=="Gold")]
        targets=np.array([classes.index(identities[i]) for i in mask])
        if set(targets)!=set(range(len(classes))):
            raise ValueError(f"{exp}: missing supervised positive")
        feats=torch.tensor(X[mask],device="cuda")
        labels=torch.tensor(targets,device="cuda")
        torch.manual_seed(rng)
        head=torch.nn.Linear(X.shape[1],len(classes),bias=False,device="cuda")
        optimizer=torch.optim.AdamW(head.parameters(),lr=.025,weight_decay=.01)
        weights=torch.tensor(1/np.bincount(targets),device="cuda",dtype=torch.float32)
        loss_history=[]
        for _ in range(120):
            optimizer.zero_grad(set_to_none=True)
            loss=torch.nn.functional.cross_entropy(head(feats),labels,weight=weights)
            loss.backward()
            optimizer.step()
            loss_history.append(float(loss.detach()))
        weight=head.weight.detach().cpu().numpy()
        prototypes=np.stack([X[np.array(mask)[targets==j]].mean(axis=0) for j in range(len(classes))])
        prototypes=prototypes/np.linalg.norm(prototypes,axis=1,keepdims=True)
        np.savez(args.output/f"{exp}.npz",weight=weight, prototypes=prototypes,
                 classes=np.asarray(classes),encoder_sha256=weight_digest,manifest_sha256=manifest_digest)
        evaluation=Counter()
        for vector, name, split in zip(X,identities,partitions,strict=True):
            if split!="train" and name in classes:
                evaluation["crops"]+=1
                evaluation["correct"]+=classes[int((weight@vector).argmax())]==name
        reports[exp]={"training_crops":len(mask),"labels":dict(Counter(identities[i] for i in mask)),
                      "box_conditioned_eval":evaluation,"loss":loss_history,
                      "checkpoint_sha256":sha(args.output/f"{exp}.npz")}
    (args.output/"report.json").write_text(json.dumps({"encoder_sha256":weight_digest,
        "manifest_sha256":manifest_digest,"experiments":reports,"image_count":len(records)},indent=2)+"\n")
    print(json.dumps({k:{a:b for a,b in v.items() if a!="loss"} for k,v in reports.items()},indent=2))


def infer(args):
    model=np.load(args.head,allow_pickle=False)
    if sha(args.encoder)!=str(model["encoder_sha256"]):
        raise ValueError("Wrong vision encoder")
    encoder=SiglipVision(args.encoder,threads=2)
    weight, prototypes, classes=model["weight"],model["prototypes"],model["classes"]
    with args.manifest.open() as stream,args.output.open("w") as out:
        for record in map(json.loads,stream):
            if record["split"]=="train":
                continue
            tick=perf_counter()
            file=args.images/(record["image_id"]+".jpg")
            if sha(file)!=record["sha256"]:
                raise ValueError("Review image hash mismatch")
            with Image.open(file) as raw:
                image=ImageOps.exif_transpose(raw).convert("RGB")
            candidates={}
            for view,origin in regions(image):
                vector=encoder.embedding(view)
                idx=int((weight@vector).argmax())
                similarity=float(prototypes[idx]@vector)
                if similarity>=.65:
                    name=str(classes[idx])
                    if similarity>candidates.get(name,{}).get("similarity",0):
                        candidates[name]={"similarity":similarity,"view":origin,"status":"REVIEW"}
            print(json.dumps({"image_id":record["image_id"],"sha256":record["sha256"],
                  "expected_verified_positives":sorted({b["ingredient_id"] for b in record["boxes"]}),
                  "exhaustive":record.get("exhaustive",True),"candidates":candidates,
                  "seconds":perf_counter()-tick},ensure_ascii=False),file=out)


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    sub=parser.add_subparsers(dest="action",required=True)
    for mode in ("train","infer"):
        command=sub.add_parser(mode)
        for name in ("encoder","images","manifest","output"):
            command.add_argument(name,type=Path)
        if mode=="infer":
            command.add_argument("--head",type=Path,required=True)
    args=parser.parse_args()
    train(args) if args.action=="train" else infer(args)
