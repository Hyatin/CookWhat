"""Cross-check COCO Flickr IDs against official Open Images author metadata."""
import argparse
from collections import Counter
import csv
import json
from pathlib import Path
import re
from urllib.parse import urlparse


def flickr_id(url):
    path = urlparse(url).path
    match = re.search(r"/(\d+)_[a-f0-9]+(?:_|\.)",path,re.I)
    return match.group(1) if match else None


def run(args):
    with args.lvis.open() as stream:
        images = list(map(json.loads,stream))
    targets = {v for r in images if (v:=flickr_id(r["original_url"]))}
    matching = {}
    with args.metadata.open(newline="") as stream:
        for pic in csv.DictReader(stream):
            iid = flickr_id(pic["OriginalURL"])
            if iid in targets and pic["Author"] and "staticflickr.com" in urlparse(pic["OriginalURL"]).netloc:
                matching.setdefault(iid,{"name":pic["Author"],"author_profile":pic["AuthorProfileURL"],
                                         "evidence_url":pic["OriginalLandingURL"],"source_license":pic["License"]})
    with args.oid.open() as stream:
        upstream = [r for r in map(json.loads,stream) if r["status"]=="staged_upstream_boxes"]
    exact = {r["sha256"] for r in upstream}
    shared_asset = {v for r in upstream if (v:=flickr_id(r["original_url"]))}
    status=Counter()
    with args.output.open("w") as stream:
        for r in images:
            iid=flickr_id(r["original_url"])
            a=matching.get(iid)
            if a:
                r["author"]=a["name"]
                r["author_reference"]=a
                r["attribution_status"]="cross_checked_flickr_photo_id"
            if r.get("sha256") in exact or iid in shared_asset:
                r["corpus_disposition"]="cross_source_duplicate"
            elif not a:
                r["corpus_disposition"]="attribution_pending"
            else:
                r["corpus_disposition"]="source_review_required"
            status[r["corpus_disposition"]]+=1
            stream.write(json.dumps(r,ensure_ascii=False)+"\n")
    args.output.with_suffix(".summary.json").write_text(json.dumps(status,indent=2)+"\n")
    print(status)


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    for name in ("lvis","oid","metadata","output"):
        parser.add_argument(name,type=Path)
    run(parser.parse_args())
