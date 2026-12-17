"""Acquire license-verified Commons candidates for underserved target classes."""
import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import fcntl
import hashlib
import html
from io import BytesIO
import json
import os
from pathlib import Path
import re
import sys
import time
from urllib.error import HTTPError
from urllib.parse import urlencode

from PIL import Image

from scripts.acquire_domain_pilot import get as fetch

API="https://commons.wikimedia.org/w/api.php"
LICENSE=re.compile(r"^https?://creativecommons.org/(licenses/by(?:-sa)?/|publicdomain/zero/)")
EXCLUDE=re.compile(r"diagram|logo|icon|drawing|illustration|recipe card",re.I)


def get(url, **kwargs):
    pacing = os.environ.get("CWV_COMMONS_PACING_FILE")
    if not pacing:
        return fetch(url, **kwargs)
    with open(pacing, "a+") as state:
        fcntl.flock(state, fcntl.LOCK_EX)
        state.seek(0)
        deadline = float(state.read().strip() or 0)
        time.sleep(max(0, deadline - time.time()))
        delay = 1.5
        try:
            return fetch(url, **kwargs)
        except HTTPError as error:
            if error.code == 429:
                retry_after = error.headers.get("Retry-After", "")
                delay = max(120, int(retry_after)) if retry_after.isdecimal() else 120
            raise
        finally:
            state.seek(0)
            state.truncate()
            state.write(str(time.time() + delay))
            state.flush()


def metadata(info,key):
    return html.unescape(re.sub(r"<[^>]*>","",info.get("extmetadata",{}).get(key,{}).get("value",""))).strip()


def plan(scope, categories, searches, pages=2, route_cache=None):
    seen = set()
    for ingredient in dict.fromkeys([*categories, *searches]):
        if ingredient not in scope:
            continue
        for mode, category in [*(("category", name) for name in categories.get(ingredient, ())),
                               *(("search", name) for name in searches.get(ingredient, {}).get("queries", ()))]:
            query = {"action": "query", "generator": "categorymembers", "gcmtitle": "Category:" + category,
                     "gcmtype": "file", "gcmlimit": 70, "prop": "imageinfo", "iiprop": "url|extmetadata|size|mime|sha1",
                     "format": "json"}
            if mode == "search":
                query = {key: value for key, value in query.items() if not key.startswith("gcm")}
                query.update(generator="search", gsrsearch=category, gsrnamespace=6, gsrlimit=40,
                             iiextmetadatafilter="Artist|LicenseUrl|LicenseShortName")
            checkpoint = None
            state = {"records": [], "continue": {}, "exhausted": False}
            if route_cache is not None:
                route_cache.mkdir(parents=True, exist_ok=True)
                name = hashlib.sha256(json.dumps([ingredient, mode, category]).encode()).hexdigest()
                checkpoint = route_cache / f"{name}.json"
                if checkpoint.exists():
                    state = json.loads(checkpoint.read_text())
                for record in state["records"]:
                    key = record["source_asset_id"]
                    if key not in seen:
                        seen.add(key)
                        yield record
            query.update(state["continue"])
            for _ in range(pages):
                if state["exhausted"]:
                    break
                response = json.loads(get(API + "?" + urlencode(query), limit=32 * 1024 * 1024))
                if "error" in response:
                    error = response["error"]
                    raise ValueError(f"Commons API {error.get('code')}: {error.get('info')}")
                added = []
                for page in response.get("query", {}).get("pages", {}).values():
                    info = next(iter(page.get("imageinfo", ())), {})
                    author = metadata(info, "Artist")
                    license_url = metadata(info, "LicenseUrl")
                    key = f"commons:{page['pageid']}"
                    if (key in seen or not author or not LICENSE.match(license_url)
                            or info.get("mime") != "image/jpeg" or info["size"] > 8 * 1024 * 1024
                            or info["width"] * info["height"] > 24_000_000 or EXCLUDE.search(page["title"])):
                        continue
                    seen.add(key)
                    added.append({"source_asset_id": key, "ingredient_hint": ingredient,
                                  "source_discovery_method": mode, "source_category": category,
                                  "upstream_title": page["title"], "source_url": info["descriptionurl"],
                                  "original_url": info["url"], "original_sha1": info["sha1"], "creator": author,
                                  "license": metadata(info, "LicenseShortName"), "license_url": license_url,
                                  "source_group_id": "commons:" + author,
                                  "label_status": "category_hint_needs_identity_and_state_review",
                                  "grade": "Bronze", "approved_for_training": False})
                continuation = response.get("continue", {})
                if checkpoint is not None:
                    state["records"].extend(added)
                    state.update({"continue": continuation, "exhausted": not continuation})
                    temporary = checkpoint.with_suffix(".tmp")
                    temporary.write_text(json.dumps(state, ensure_ascii=False))
                    temporary.replace(checkpoint)
                yield from added
                if not continuation:
                    break
                query.update(continuation)


def download(root, records, excludes, workers=4, quotas=None):
    root.mkdir(exist_ok=True,parents=True)
    (root/"images").mkdir(exist_ok=True)
    manifest=root/"assets.jsonl"
    previous=list(map(json.loads,manifest.open())) if manifest.exists() else []
    resume={r["source_asset_id"] for r in previous if (root/r["path"]).is_file()}
    digests={r["sha256"] for r in previous}
    source_urls=set()
    seen_sources=set()
    class_counts=Counter(r["ingredient_hint"] for r in previous if r["source_asset_id"] in resume)
    for file in excludes:
        for record in map(json.loads,file.open()):
            if record.get("sha256"):
                digests.add(record["sha256"])
            source_url = record.get("source_url") or record.get("source")
            if source_url:
                source_urls.add(source_url)
            if record.get("source_asset_id"):
                seen_sources.add(record["source_asset_id"])
    def receive(row):
        if quotas is not None and class_counts[row["ingredient_hint"]] >= quotas[row["ingredient_hint"]]:
            return None
        try:
            data=get(row["original_url"])
            source_sha=row["original_sha1"]
            base=16 if re.fullmatch(r"[a-f0-9]{40}",source_sha) else 36
            if int(hashlib.sha1(data).hexdigest(),16)!=int(source_sha,base):
                raise ValueError("Source checksum changed")
            with Image.open(BytesIO(data),formats=["JPEG"]) as image:
                image.verify()
            return data
        except (OSError,ValueError) as error:
            print(f"{row['source_asset_id']}: {error}", file=sys.stderr, flush=True)
            return None
    seen_sources.update(resume)
    pending=[r for r in records if r["source_asset_id"] not in seen_sources
             and r["source_url"] not in source_urls]
    counts=Counter()
    with manifest.open("a",buffering=1) as stream,ThreadPoolExecutor(max_workers=workers) as pool:
        for row,data in zip(pending,pool.map(receive,pending),strict=True):
            if quotas is not None and class_counts[row["ingredient_hint"]] >= quotas[row["ingredient_hint"]]:
                continue
            if data is None:
                counts["retryable_error"]+=1
                continue
            digest=hashlib.sha256(data).hexdigest()
            if digest in digests:
                counts["exact_duplicate"]+=1
                continue
            digests.add(digest)
            path="images/"+digest+".jpg"
            temporary = (root/path).with_suffix(".part")
            temporary.write_bytes(data)
            temporary.replace(root/path)
            row={**row,"sha256":digest,"path":path,"acquired_utc":datetime.now(timezone.utc).isoformat()}
            stream.write(json.dumps(row,ensure_ascii=False)+"\n")
            counts["downloaded"]+=1
            class_counts[row["ingredient_hint"]]+=1
    print(json.dumps({"selected_with_license":len(records),"new_outcomes":counts},indent=2))


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    for key in ("targets","mapping","output"):
        p.add_argument(key,type=Path)
    p.add_argument("--exclude",type=Path,action="append",default=[])
    p.add_argument("--file-search", action="store_true")
    p.add_argument("--workers",type=int,choices=range(1,5),default=4)
    a=p.parse_args()
    a.output.mkdir(parents=True,exist_ok=True)
    selection=a.output/"selection.jsonl"
    if not selection.exists():
        scope={r["ingredient_id"] for r in json.loads(a.targets.read_text())["targets"]}
        mapping=json.loads(a.mapping.read_text())
        searches=mapping["commons_file_search_v2"] if a.file_search else {}
        categories={} if a.file_search else mapping
        result=list(plan(scope,categories,searches))
        selection.write_text("".join(json.dumps(r,ensure_ascii=False)+"\n" for r in result))
    download(a.output,list(map(json.loads,selection.open())),a.exclude,a.workers)
