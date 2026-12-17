"""Freeze reviewed full-image supervision and check provenance and split isolation."""
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import shutil

from PIL import Image, ImageOps


def read(path, key):
    with path.open() as stream:
        return {r[key]: r for r in map(json.loads, stream)}


def build(hybrid, lanes, output):
    training = hybrid/"training"
    source = read(hybrid/"openimages/assets.jsonl", "image_id")
    splits = read(training/"provisional-split.jsonl", "image_id")
    coco = json.loads((training/"train_review/_annotations.coco.json").read_text())
    metadata = {r["source_id"]:r for r in coco["images"]}
    selected = []
    for key, row in read(lanes, "image_id").items():
        if not row["reviewed_positive_boxes"]:
            continue
        if row["calibration_only"] or row["supervision"] not in {"Gold","Silver"}:
            raise ValueError(f"{key}: unauthorized supervision")
        asset, split, meta = source[key], splits[key], metadata[key]
        if (asset["license"] != "https://creativecommons.org/licenses/by/2.0/" or not asset["author"]
                or split["group"] != row["group"] or split["provisional_split"] != row["split"]
                or asset["sha256"] != row["sha256"]):
            raise ValueError(f"{key}: provenance or split mismatch")
        src = hybrid/"openimages"/asset["path"]
        if hashlib.sha256(src.read_bytes()).hexdigest() != row["sha256"]:
            raise ValueError(f"{key}: image hash mismatch")
        with Image.open(src) as image:
            size = ImageOps.exif_transpose(image).size
        if size != (meta["width"],meta["height"]):
            raise ValueError(f"{key}: dimensions or orientation changed")
        for box in row["reviewed_positive_boxes"]:
            x,y,w,h = box["bbox"]
            if not (x>=0 and y>=0 and w>0 and h>0 and x+w<=size[0]+1e-5 and y+h<=size[1]+1e-5):
                raise ValueError(f"{key}: invalid bounding box")
        selected.append((src, {"id":key,"path":f"images/{key}.jpg","size":size,"sha256":row["sha256"],
           "group":row["group"],"split":row["split"],"grade":row["supervision"],"boxes":row["reviewed_positive_boxes"],
           "phash":split["phash"],"author":asset["author"],"license":asset["license"],"source_url":asset["landing_url"]}))
    a = [r for _,r in selected if r["split"]=="train"]
    b = [r for _,r in selected if r["split"]=="dev"]
    distance = min((int(i["phash"],16)^int(j["phash"],16)).bit_count() for i in a for j in b)
    if distance<=6 or {r["group"] for r in a}&{r["group"] for r in b}:
        raise ValueError("Train/dev scene leakage")
    (output/"images").mkdir(parents=True,exist_ok=True)
    for src,row in selected:
        shutil.copyfile(src,output/row["path"])
    (output/"manifest.json").write_text(json.dumps([r for _,r in selected],ensure_ascii=False,indent=2))
    print(Counter((r["split"],r["grade"]) for _,r in selected), "minimum cross-split pHash distance", distance)


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    for name in ("hybrid","lanes","output"):
        parser.add_argument(name,type=Path)
    args=parser.parse_args()
    build(args.hybrid,args.lanes,args.output)
