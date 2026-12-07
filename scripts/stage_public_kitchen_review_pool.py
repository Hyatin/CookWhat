"""Acquire licensed Commons candidates for new human holdout review."""
import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
import hashlib
from html import unescape
import io
import json
from pathlib import Path
import re
from urllib.parse import urlencode,urlparse
from urllib.request import Request,urlopen

from PIL import Image

QUERIES = {
    "single":("kitchen cutting board raw vegetables photograph","raw fish on kitchen cutting board", "preparing onions kitchen"),
    "multiple":("ingredients arranged kitchen counter","raw ingredients mise en place vegetables kitchen",
                "vegetables cutting boards ingredients preparation"),
    "fridge":("open refrigerator food shelves home","inside domestic refrigerator groceries"),
    "packaged":("food packaging kitchen counter groceries","milk carton kitchen cheese package",
                "canned food shelves pantry home"),
    "occluded":("cooking food preparation ingredients hands kitchen","vegetables in grocery bag kitchen",
                "mixed groceries kitchen table"),
    "prepared":("chopping vegetables kitchen home cutting board","sliced vegetables preparation kitchen counter",
                "raw mushrooms cooking preparation kitchen"),
    "negative":("empty domestic kitchen countertop utensils","empty refrigerator kitchen shelves"),
}
UA="CookWhatVisionCorpus/1.3 (local ingredient benchmark research; source attribution preserved)"


def request(url,limit):
    with urlopen(Request(url,headers={"User-Agent":UA}),timeout=16) as response:
        payload=response.read(limit+1)
    if len(payload)>limit:
        raise ValueError("Response exceeds size limit")
    return payload


def search(output):
    found={}
    for scene,queries in QUERIES.items():
        for query in queries:
            fields={"action":"query","generator":"search","gsrsearch":query,"gsrnamespace":6,"gsrlimit":40,
                    "prop":"imageinfo","iiprop":"url|extmetadata|sha1","iiurlwidth":1024,"format":"json"}
            key=hashlib.sha256(query.encode()).hexdigest()[:12]
            cache=output/f"query-{key}.json"
            try:
                if not cache.exists():
                    cache.write_bytes(request("https://commons.wikimedia.org/w/api.php?"+urlencode(fields),8*1024*1024))
                payload=json.loads(cache.read_text())
                for record in payload.get("query",{}).get("pages",{}).values():
                    info=record.get("imageinfo",[{}])[0]
                    meta=info.get("extmetadata",{})
                    license_url=meta.get("LicenseUrl",{}).get("value","")
                    author=meta.get("Artist",{}).get("value","")
                    title=record["title"]
                    url=info.get("thumburl") or info.get("url","")
                    if not title.lower().endswith((".jpg",".jpeg")) or any(word in title.lower() for word in
                            ("generated","illustration","poster","logo","screenshot")):
                        continue
                    if urlparse(url).hostname!="upload.wikimedia.org":
                        continue
                    if not author or not license_url.startswith(("https://creativecommons.org/licenses/by/",
                                                              "https://creativecommons.org/licenses/by-sa/")):
                        continue
                    row=found.setdefault(record["pageid"],{"asset_id":record["pageid"],"title":title,
                        "source":info.get("descriptionurl"),"original_url":info.get("url"),"download_url":url,
                        "original_sha1":info.get("sha1"),"creator":unescape(re.sub(r"<[^>]+>","",author)),
                        "creator_attribution_html":author,"license":license_url,"scene_hints":[],"split":"holdout_review",
                        "domain":"public_kitchen_candidate","labels_verified":False})
                    if scene not in row["scene_hints"]:
                        row["scene_hints"].append(scene)
            except (OSError,ValueError,KeyError) as error:
                print(query,str(error),flush=True)
    return list(found.values())


def photo(row,output):
    try:
        path=output/"images"/f'{row["asset_id"]}.jpg'
        data=path.read_bytes() if path.exists() else request(row["download_url"],12*1024*1024)
        with Image.open(io.BytesIO(data),formats=["JPEG"]) as image:
            width,height=image.size
            if width*height>30_000_000 or min(width,height)<128:
                raise ValueError("Image dimension gate")
            image.verify()
        if not path.exists():
            scratch=path.with_suffix(".part")
            scratch.write_bytes(data)
            scratch.replace(path)
        return dict(row,path=str(path.relative_to(output)),width=width,height=height,
                    sha256=hashlib.sha256(data).hexdigest(),status="real_photo_candidate_semantics_unverified")
    except (OSError,ValueError,SyntaxError) as error:
        return dict(row,status="download_error",reason=str(error))


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output",type=Path)
    parser.add_argument("--limit",type=int,default=400)
    args=parser.parse_args()
    args.output.mkdir(parents=True,exist_ok=True)
    (args.output/"images").mkdir(exist_ok=True)
    candidates=search(args.output)[:args.limit]
    counts=Counter()
    with ThreadPoolExecutor(4) as pool,(args.output/"review-pool.jsonl").open("w",buffering=1) as stream:
        for record in pool.map(lambda row:photo(row,args.output),candidates):
            counts[record["status"]]+=1
            stream.write(json.dumps(record,ensure_ascii=False)+"\n")
    (args.output/"review-pool-summary.json").write_text(json.dumps(counts,indent=2)+"\n")
    print(counts,flush=True)
