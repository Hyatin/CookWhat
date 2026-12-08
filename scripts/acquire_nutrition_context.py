"""Fetch one licensed overhead context photo per official train dish when available."""
import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
import csv
import hashlib
from io import BytesIO
import json
from pathlib import Path
from urllib.parse import urlencode

from PIL import Image

from scripts.acquire_domain_pilot import get

ROOT="https://storage.googleapis.com/nutrition5k_dataset/"
API="https://storage.googleapis.com/storage/v1/b/nutrition5k_dataset/o"
PREFIX="nutrition5k_dataset/imagery/realsense_overhead/"


def inventory(directory):
    index=directory/"image-index.json"
    if index.exists():
        return json.loads(index.read_text())
    path={}
    arguments={"prefix":PREFIX,"maxResults":1000,
               "fields":"items(name,size,generation),nextPageToken"}
    while True:
        response=json.loads(get(API+"?"+urlencode(arguments)))
        for item in response.get("items",()):
            key=item["name"]
            if key.endswith("/rgb.png"):
                path[key.split("/")[-2]]=item
        if not response.get("nextPageToken"):
            break
        arguments["pageToken"]=response["nextPageToken"]
    index.write_text(json.dumps(path,indent=2)+"\n")
    return path


def run(directory):
    known=set((directory/"rgb_train_ids.txt").read_text().split())
    ingredients={}
    for file in sorted(directory.glob("dish_metadata_cafe*.csv")):
        with file.open() as stream:
            for row in csv.reader(stream):
                ingredients[row[0]]=row[8::7]
    objects=inventory(directory)
    pending=sorted(known & objects.keys() & ingredients.keys())
    (directory/"images").mkdir(exist_ok=True)
    records=directory/"assets.jsonl"
    seen=set()
    digests=set()
    if records.exists():
        for row in map(json.loads,records.open()):
            if (directory/row["path"]).is_file():
                seen.add(row["source_asset_id"])
                digests.add(row["sha256"])
    def acquire(key):
        item=objects[key]
        asset_name=item["name"]
        source=ROOT+asset_name+"?"+urlencode({"generation":item["generation"]})
        try:
            data=get(source)
            if int(item["size"])!=len(data):
                raise ValueError("Source size changed")
            with Image.open(BytesIO(data),formats=["PNG"]) as img:
                width,height=img.size
                img.verify()
            digest=hashlib.sha256(data).hexdigest()
            return key,source,data,digest,width,height
        except (OSError,ValueError):
            return key,source,None,None,None,None
    counts=Counter()
    with ThreadPoolExecutor(max_workers=8) as pool,records.open("a",buffering=1) as stream:
        for key,source,data,digest,width,height in pool.map(acquire,(key for key in pending if key not in seen)):
            if data is None:
                counts["retryable_error"]+=1
                continue
            if digest in digests:
                counts["exact_duplicate"]+=1
                continue
            path="images/"+key+".png"
            (directory/path).write_bytes(data)
            digests.add(digest)
            seen.add(key)
            row={"source_asset_id":key,"source_group_id":"nutrition5k:"+key,"source_url":source,
                 "creator":"Thames et al. / Google Research Nutrition5k","license":"CC BY 4.0",
                 "license_url":"https://creativecommons.org/licenses/by/4.0/",
                 "source_version":"Nutrition5k public GCS object generation",
                 "upstream_split":"train","sha256":digest,"path":path,"width":width,"height":height,
                 "ingredient_metadata":ingredients[key],"labels":"prepared_scene_context_only",
                 "ingredient_box_training_eligible":False}
            stream.write(json.dumps(row,ensure_ascii=False)+"\n")
            counts["downloaded"]+=1
    print(json.dumps({"available_train_overhead":len(pending),"persisted_unique_images":len(seen),
                     "new_outcomes":counts,"purpose":"context_only"},indent=2))


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("directory",type=Path)
    run(p.parse_args().directory)
