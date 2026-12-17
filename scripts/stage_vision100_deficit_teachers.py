"""Stage licensed weak identity candidates for new, disjoint teacher inference."""
import argparse
from collections import Counter, defaultdict
import hashlib
from io import BytesIO
import json
import os
from pathlib import Path

from PIL import Image, ImageOps

from scripts.report_vision100_coverage import rows


def stage(sources, exclude, targets, output, cap, group_cap=1, resize=False, validation=(),
          eligible_labels=None, known_boxed=()):
    excluded={r.get("original_sha256",r["sha256"]) for file in exclude for r in rows(file) if r.get("sha256")}
    excluded.update(r["sha256"] for r in validation)
    excluded.update(known_boxed)
    heldout_groups = {r["source_group_id"] for r in validation}
    heldout_hashes = {r["phash"] for r in validation}
    lexicon={r["ingredient_id"]:r["labels"]["en"].lower() for r in json.loads(targets.read_text())["targets"]}
    grouped=defaultdict(list)
    for source in sources:
        for record in rows(source/"assets.jsonl"):
            label=record.get("ingredient_hint") or record.get("ingredient_id")
            if (label in lexicon and record.get("sha256") and record["sha256"] not in excluded
                    and (eligible_labels is None or label in eligible_labels)
                    and record.get("source_group_id") and record.get("source_asset_id")
                    and record.get("source_url") and record.get("license_url", "").startswith(
                        ("https://creativecommons.org/", "http://creativecommons.org/"))):
                grouped[label].append((source,record))
    output.mkdir(parents=True,exist_ok=True)
    (output/"images").mkdir(exist_ok=True)
    counts=Counter()
    groups=Counter()
    for label, assets in sorted(grouped.items(),key=lambda x:(len(x[1]),x[0])):
        for source, record in sorted(assets,key=lambda item:item[1]["sha256"]):
            if counts[label]>=cap:
                break
            digest=record["sha256"]
            group=record["source_group_id"]
            if digest in excluded or group in heldout_groups or groups[group]>=group_cap:
                continue
            path=source/record["path"]
            if hashlib.sha256(path.read_bytes()).hexdigest()!=digest:
                raise ValueError(f"{path}: asset digest changed")
            if heldout_hashes:
                from scripts.build_vision300_beta_fixture import perceptual
                try:
                    fingerprint, _ = perceptual(path)
                except (OSError, ValueError, Image.DecompressionBombError):
                    continue
                if any((fingerprint ^ previous).bit_count() <= 6 for previous in heldout_hashes):
                    continue
            dest=output/"images"/(digest+".jpg")
            image_digest = digest
            if resize:
                dest=dest.with_suffix(".png")
                if dest.exists():
                    with Image.open(dest,formats=["PNG"]) as cached:
                        cached.verify()
                    image_digest=hashlib.sha256(dest.read_bytes()).hexdigest()
                else:
                    try:
                        with Image.open(path) as raw:
                            image=ImageOps.exif_transpose(raw).convert("RGB")
                        image.thumbnail((768,768),Image.Resampling.LANCZOS)
                    except (OSError,ValueError,TypeError,Image.DecompressionBombError) as error:
                        with (output/"rejected-decode.jsonl").open("a") as rejected:
                            rejected.write(json.dumps({"sha256":digest,"id":record["source_asset_id"],
                                                       "reason":str(error)})+"\n")
                        continue
                    image.info.clear()
                    buffer=BytesIO()
                    image.save(buffer,format="PNG",compress_level=1)
                    data=buffer.getvalue()
                    temporary=dest.with_suffix(".tmp")
                    temporary.write_bytes(data)
                    temporary.replace(dest)
                    image_digest=hashlib.sha256(data).hexdigest()
            elif not dest.exists():
                os.link(path,dest)
            groups[group]+=1
            excluded.add(digest)
            counts[label]+=1
            yield {"id":record["source_asset_id"],"sha256":image_digest,"original_sha256":digest,"path":str(dest.relative_to(output)),
                   "localization_prompts":[lexicon[label]],
                   "truth":[],"source_hint":label,"source_group_id":group,"stratum":"weak_identity",
                   "source_url":record["source_url"],"source_license":record["license_url"]}


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("targets",type=Path)
    parser.add_argument("output",type=Path)
    parser.add_argument("--source",type=Path,action="append",required=True)
    parser.add_argument("--exclude",type=Path,action="append",default=[])
    parser.add_argument("--cap",type=int,default=80)
    parser.add_argument("--group-cap",type=int,default=1)
    parser.add_argument("--resize-losslessly",action="store_true")
    args=parser.parse_args()
    args.output.mkdir(parents=True,exist_ok=True)
    reference=args.output/"reference.jsonl"
    if reference.exists():
        raise ValueError("Frozen teacher wave already exists")
    records=list(stage(args.source,args.exclude,args.targets,args.output,args.cap,args.group_cap,args.resize_losslessly))
    reference.write_text("".join(json.dumps(r,ensure_ascii=False)+"\n" for r in records))
    lexicon={r["ingredient_id"]:r["labels"]["en"].lower().replace("(fresh)","").strip()
             for r in json.loads(args.targets.read_text())["targets"]}
    names=sorted({lexicon[r["source_hint"]] for r in records})
    (args.output/"dino-classes.json").write_text(json.dumps(names,ensure_ascii=False))
    print(json.dumps({"photos":len(records),"classes":len(names),"class_counts":Counter(r["source_hint"] for r in records)},ensure_ascii=False))
