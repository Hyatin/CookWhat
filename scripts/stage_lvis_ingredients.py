"""Stage class-filtered LVIS boxes and original COCO image license records."""
import argparse
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
import hashlib
import io
import json
from pathlib import Path
import urllib.request
from zipfile import ZipFile

import ijson
from PIL import Image


def records(archive, member, prefix):
    with ZipFile(archive) as table, table.open(member) as stream:
        yield from ijson.items(stream, prefix + ".item", use_float=True)


def plan(args):
    member = "lvis_v1_train.json"
    coco_member = "annotations/instances_train2017.json"
    mapping = json.loads(args.mapping.read_text())["lvis_v1"]
    categories = {r["id"]:r["name"] for r in records(args.lvis,member,"categories") if r["name"] in mapping}
    if set(categories.values()) != mapping.keys():
        raise ValueError(f"Unmatched LVIS labels: {mapping.keys()-set(categories.values())}")
    requirements = defaultdict(list)
    for a in records(args.lvis,member,"annotations"):
        if a["category_id"] not in categories:
            continue
        label = categories[a["category_id"]]
        requirements[a["image_id"]].append({"source_label":label,"source_category_id":a["category_id"],
            "ingredient_id":mapping[label][0],"ann_id":a["id"],"bbox_xywh":a["bbox"],
            "label_origin":"upstream_human_lvis","food_state_status":"review_required"})
    licenses = {x["id"]:x for x in records(args.coco,coco_member,"licenses")
                if x["id"] in {4,5}}
    rows = []
    for image in records(args.coco,coco_member,"images"):
        if image["id"] not in requirements or image["license"] not in licenses or not image.get("flickr_url"):
            continue
        rows.append({"image_id":image["id"],"source_version":"LVIS v1.0 train / COCO train2017",
                     "original_url":image["flickr_url"],"source_group":str(image["id"]),"license":licenses[image["license"]]["url"],
                     "license_name":licenses[image["license"]]["name"],"author":None,
                     "attribution_status":"author_lookup_pending","split":"train_review","domain":"coco_web",
                     "width":image["width"],"height":image["height"],"file_name":image["file_name"],
                     "boxes":requirements[image["id"]]})
    rows.sort(key=lambda r:hashlib.sha256(str(r["image_id"]).encode()).digest())
    print("LVIS licensed derivative candidate pool",len(rows),flush=True)
    return rows[:args.limit]


def download(row, output):
    path = output/"images"/row["file_name"]
    try:
        if path.exists():
            data = path.read_bytes()
        else:
            url = "https://s3.amazonaws.com/images.cocodataset.org/train2017/"+row["file_name"]
            with urllib.request.urlopen(url,timeout=15) as result:
                data = result.read(24*1024*1024+1)
        if len(data)>24*1024*1024:
            raise ValueError("File limit")
        with Image.open(io.BytesIO(data),formats=["JPEG"]) as file:
            if file.size!=(row["width"],row["height"]):
                raise ValueError("Image dimension mismatch")
            file.verify()
        if not path.exists():
            scratch = path.with_suffix(".part")
            scratch.write_bytes(data)
            scratch.replace(path)
        return dict(row,status="staged_pending_attribution_and_state_review",path=str(path.relative_to(output)),
                    sha256=hashlib.sha256(data).hexdigest())
    except (OSError,ValueError,SyntaxError) as error:
        return dict(row,status="download_error",reason=str(error))


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    for name in ("lvis","coco","mapping","output"):
        parser.add_argument(name,type=Path)
    parser.add_argument("--limit",type=int,default=3000)
    args=parser.parse_args()
    args.output.mkdir(parents=True,exist_ok=True)
    (args.output/"images").mkdir(exist_ok=True)
    manifest=args.output/"selection.jsonl"
    if not manifest.exists():
        manifest.write_text("".join(json.dumps(x,ensure_ascii=False)+"\n" for x in plan(args)))
    rows=list(map(json.loads,manifest.open()))
    counts=Counter()
    with ThreadPoolExecutor(24) as workers,(args.output/"assets.jsonl").open("w",buffering=1) as stream:
        for record in workers.map(lambda x:download(x,args.output),rows):
            counts[record["status"]]+=1
            stream.write(json.dumps(record,ensure_ascii=False)+"\n")
    (args.output/"summary.json").write_text(json.dumps(counts,indent=2)+"\n")
    print(counts)
