"""Evaluate frozen text/image retrieval without rerunning teacher localization."""
import argparse
from collections import Counter, defaultdict
import hashlib
import json
from pathlib import Path
from statistics import median
from time import perf_counter

import numpy as np
from PIL import Image, ImageOps

from backend.app.vision.providers.siglip2 import SiglipVision, encode_prompts, session
from scripts.report_vision100_coverage import rows


def sha(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def tiles(w,h):
    yield (0,0,w,h)
    for x,y in ((0,0),(.38,0),(0,.38),(.38,.38)):
        yield (int(x*w),int(y*h),int((x+.62)*w),int((y+.62)*h))


def iou(a,b):
    common=max(0,min(a[2],b[2])-max(a[0],b[0]))*max(0,min(a[3],b[3])-max(a[1],b[1]))
    return common/((a[2]-a[0])*(a[3]-a[1])+(b[2]-b[0])*(b[3]-b[1])-common) if common else 0


def regions(row,w,h):
    for hit in sorted(row["detections"],key=lambda d:-d["confidence"]):
        if not hit.get("box"):
            continue
        x,y,u,v=hit["box"]
        x,y,u,v=max(0,x),max(0,y),min(w,u),min(h,v)
        if u>x and v>y and .035*w*h <= (u-x)*(v-y) <= .8*w*h:
            yield tuple(map(round,(x,y,u,v)))


def bank(args, encoder, labels, target_names, holdout):
    cached=args.output/"bank.npz"
    encoder_hash=sha(args.encoder)
    manifest_hash=sha(args.fixture)
    if cached.exists():
        data=np.load(cached,allow_pickle=False)
        if str(data["encoder_sha"])!=encoder_hash or str(data["manifest_sha"])!=manifest_hash or list(data["labels"])!=labels:
            raise ValueError("Retrieval bank identity changed")
        return data["text"],data["visual"],data["available"]
    text_model=session(args.text,2)
    prompts=["a photograph of "+target_names[key]+", a food ingredient" for key in labels]
    text=encode_prompts(text_model,args.tokenizer,prompts)
    del text_model
    samples=defaultdict(list)
    for row in json.loads(args.fixture.read_text()):
        if row["split"]!="train" or row["sha256"] in holdout:
            continue
        for box in row["boxes"]:
            if box["ingredient_id"] in target_names:
                samples[box["ingredient_id"]].append((row,box))
    visual=np.zeros_like(text)
    available=np.zeros(len(labels),dtype=bool)
    journal=args.output/"bank.classes.jsonl"
    finished={}
    if journal.exists():
        for row in rows(journal):
            if row["encoder_sha"]!=encoder_hash or row["manifest_sha"]!=manifest_hash:
                raise ValueError("Cached exemplar provenance mismatch")
            finished[row["class"]]=row
    with journal.open("a",buffering=1) as log:
        for index,key in enumerate(labels):
            if key not in samples:
                continue
            if key not in finished:
                picked=set()
                vectors=[]
                for row,box in sorted(samples[key],key=lambda pair:(
                        {"Gold":0,"Silver":1,"Bronze":2}[pair[0]["grade"]],-pair[0].get("weight",1),pair[0]["sha256"])):
                    group=row["group"]
                    if group in picked:
                        continue
                    src=args.fixture.parent/row["path"]
                    if sha(src)!=row["sha256"]:
                        raise ValueError(f"{row['id']}: image changed")
                    with Image.open(src) as raw:
                        image=ImageOps.exif_transpose(raw).convert("RGB")
                    x,y,w,h=box["bbox"]
                    vectors.append(encoder.embedding(image.crop((x,y,x+w,y+h))))
                    picked.add(group)
                    if len(vectors)>=args.exemplars:
                        break
                vector=np.mean(vectors,axis=0)
                data={"class":key,"encoder_sha":encoder_hash,"manifest_sha":manifest_hash,
                      "sources":len(picked),"vector":(vector/np.linalg.norm(vector)).tolist()}
                log.write(json.dumps(data)+"\n")
                finished[key]=data
            visual[index]=finished[key]["vector"]
            available[index]=True
    np.savez(cached,text=text,visual=visual,available=available,labels=labels,encoder_sha=encoder_hash,manifest_sha=manifest_hash)
    return text,visual,available


def candidate(feature,text,visual,available,policy):
    text_scores=text@feature
    if policy=="visual":
        scores=np.where(available,visual@feature,-np.inf)
    elif policy=="hybrid":
        scores=np.where(available,text_scores*.65+(visual@feature)*.35,text_scores*.65+.12)
    else:
        scores=text_scores
    best,second=np.argsort(scores)[-2:][::-1]
    return int(best),float(scores[best]),float(scores[best]-scores[second])


def summarize(items,reference,threshold,margin):
    counts=Counter()
    times=[]
    matched_classes = set()
    for row in items:
        truth=set(reference[row["id"]]["truth"])
        accepted={p["name"] for p in row["predictions"] if p["score"]>=threshold and p["gap"]>=margin}
        matched_classes.update(accepted & truth)
        counts.update(images=1,truth=len(truth),predicted=len(accepted),hits=len(accepted&truth),
                      false=len(accepted-truth),useful_photos=bool(accepted&truth),
                      multi_complete=len(truth)>1 and truth<=accepted,
                      multi_exact=len(truth)>1 and truth==accepted,
                      nonfood_images=not truth,nonfood_output=not truth and bool(accepted))
        times.append(row["seconds"])
    return {**counts,"threshold":threshold,"margin":margin,"p50":median(times),
            "p95":float(np.quantile(times,.95)),"matched_classes":len(matched_classes)}


def run(args):
    targets=json.loads(args.targets.read_text())["targets"]
    names={r["ingredient_id"]:r["labels"]["en"] for r in targets}
    labels=list(names)
    ref={r["id"]:r for r in rows(args.roster)}
    geometry={r["id"]:r for r in json.loads(args.proposals.read_text())["per_image"]}
    args.output.mkdir(parents=True,exist_ok=True)
    encoder=SiglipVision(args.encoder,threads=2)
    text,visual,available=bank(args,encoder,labels,names,{r["sha256"] for r in ref.values()})
    journal=args.output/"photos.jsonl"
    found={r["id"]:r for r in rows(journal)}
    with journal.open("a",buffering=1) as log:
        for key,row in ref.items():
            if key in found:
                continue
            src=args.roster.parent/row["path"]
            if sha(src)!=row["sha256"]:
                raise ValueError(f"{key}: diagnostic hash changed")
            start=perf_counter()
            with Image.open(src) as raw:
                image=ImageOps.exif_transpose(raw).convert("RGB")
            layout=list(tiles(*image.size))
            focus=[layout[0]]
            for box in regions(geometry[key],*image.size):
                if all(iou(box,g)<.6 for g in focus):
                    focus.append(box)
                if len(focus)==5:
                    break
            marks={}
            features={}
            for name,boxes in (("text_full",layout[:1]),("text_tiles",layout),("visual_tiles",layout),
                              ("hybrid_tiles",layout),("hybrid_regions",focus)):
                policy=name.split("_")[0]
                elapsed=0
                predictions=[]
                for box in boxes:
                    if box not in features:
                        tick=perf_counter()
                        features[box]=(encoder.embedding(image.crop(box)),perf_counter()-tick)
                    feature,cost=features[box]
                    elapsed+=cost
                    label,score,gap=candidate(feature,text,visual,available,policy)
                    predictions.append(dict(name=labels[label],score=score,gap=gap,box=box))
                marks[name]=dict(id=key,predictions=predictions,seconds=elapsed)
            found[key]=dict(id=key,methods=marks,total_seconds=perf_counter()-start)
            log.write(json.dumps(found[key],ensure_ascii=False)+"\n")
    reports={}
    for method,threshold in (("text_full",.12),("text_tiles",.12),("visual_tiles",.40),
                             ("hybrid_tiles",.21),("hybrid_regions",.21)):
        results=[r["methods"][method] for r in found.values()]
        reports[method]={"open":summarize(results,ref,-1,0),"gated":summarize(results,ref,threshold,.012)}
    result={"text_classes":len(labels),"visual_classes":int(available.sum()),"methods":reports,
            "timing_scope":"crop encoding only; cached student proposal generation excluded"}
    (args.output/"summary.json").write_text(json.dumps(result,ensure_ascii=False,indent=2))
    print(json.dumps(result,ensure_ascii=False))


def dino_heldout(args, predictions):
    """Use archived DINO boxes on a split never included in the visual bank."""
    shapes = json.loads(args.fixture.read_text())
    bankdata = np.load(args.output/"bank.npz",allow_pickle=False)
    if str(bankdata["manifest_sha"])!=sha(args.fixture) or str(bankdata["encoder_sha"])!=sha(args.encoder):
        raise ValueError("Held-out run and feature bank differ")
    labels=list(bankdata["labels"])
    encoder=SiglipVision(args.encoder,threads=2)
    by_id={r["id"]:r for r in rows(predictions)}
    measures=Counter()
    details=[]
    for row in shapes:
        archived=by_id.get(row["id"])
        if row["split"]!="dev" or not archived:
            continue
        if row["sha256"]!=archived["sha256"]:
            raise ValueError("Held-out archive image mismatch")
        src=args.fixture.parent/row["path"]
        if sha(src)!=row["sha256"]:
            raise ValueError("Held-out image changed")
        with Image.open(src) as raw:
            image=ImageOps.exif_transpose(raw).convert("RGB")
        image.thumbnail((768,768),Image.Resampling.LANCZOS)
        w,h=archived["image_size"]
        if image.size!=(w,h):
            raise ValueError("Held-out archive geometry changed")
        focus=[]
        geometry={"detections":[{"box":p["bbox_xyxy"],"confidence":p["score"]}
                               for p in archived["predictions"] if "bbox_xyxy" in p]}
        for box in regions(geometry,w,h):
            if all(iou(box,existing)<.60 for existing in focus):
                focus.append(box)
            if len(focus)==5:
                break
        matches=set()
        predicted=[]
        for box in focus:
            ix,score,gap=candidate(encoder.embedding(image.crop(box)),bankdata["text"],
                                   bankdata["visual"],bankdata["available"],"hybrid")
            predicted.append({"name":labels[ix],"score":score,"gap":gap,"box":box})
            if score>=.21 and gap>=.012:
                matches.add(labels[ix])
        truth={b["ingredient_id"] for b in row["boxes"]}
        measures.update(images=1,known_truth=len(truth),known_hits=len(truth&matches),
                        raw_known_hits=len(truth & {p["name"] for p in predicted}),
                        accepted=len(matches))
        details.append({"id":row["id"],"known_truth":sorted(truth),"predictions":predicted})
    output={"counts":dict(measures),"per_image":details,"scope":"known positive identities on held-out images only"}
    (args.output/"archived-dino-heldout.json").write_text(json.dumps(output,ensure_ascii=False,indent=2))
    print(json.dumps(measures))


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    for name in ("fixture","targets","roster","proposals","encoder","text","tokenizer","output"):
        p.add_argument(name,type=Path)
    p.add_argument("--exemplars",type=int,default=2)
    p.add_argument("--archived-dino",type=Path)
    args=p.parse_args()
    if args.archived_dino:
        dino_heldout(args,args.archived_dino)
    else:
        run(args)
