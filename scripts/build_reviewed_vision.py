"""Build a versioned, physically checked dataset from reviewed local assets."""
import argparse
import base64
from collections import Counter
import csv
import hashlib
from itertools import product
import json
import math
from pathlib import Path
import shutil
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from PIL import Image

from backend.app.vision.fixed_detector_v2.hashing import compute_phash

ROOT = Path("data/vision/fixed_detector_v2")
LICENSE = "https://creativecommons.org/licenses/by/2.0/"


def digest(data):
    return hashlib.sha256(data).hexdigest()


def metadata(root, ids):
    found = {}
    for split in ("validation", "train"):
        path = root / split / "metadata/image_ids.csv"
        with path.open(newline="") as stream:
            for row in csv.DictReader(stream):
                identifier = row["ImageID"]
                if identifier in ids:
                    found[identifier] = row
                    ids.remove(identifier)
                if not ids:
                    return found
    return found


def partition_negative(asset):
    role = asset["provenance"].get("negative_role")
    if asset.get("positive_or_negative") != "negative":
        return "quarantine" if role else None
    if asset["annotations"] or asset["class_ids"]:
        return "quarantine"
    return {"calibration_only": "calibration", "evaluation_negative": "negative_eval"}.get(role, "quarantine")


def build(root, version, metadata_root):
    cfg = json.loads((root / "configs/v2_config.json").read_text())
    classes = cfg["classes"]
    assets = json.loads((root / "candidate_manifest.json").read_text())
    review_path = root / "configs/sprint01_semantic_review.csv"
    with review_path.open(newline="") as stream:
        reviews = {r["asset_id"]: r for r in csv.DictReader(stream)}
    split_ids = {name: set(json.loads((root / f"splits/{name}_image_ids.json").read_text()))
                 for name in ("train", "dev")}
    if split_ids["train"] & split_ids["dev"]:
        raise ValueError("Overlapping historical split IDs")
    rows = metadata(metadata_root, {a["provenance"]["source_asset_id"] for a in assets})
    releases = root / "releases"
    releases.mkdir(exist_ok=True)
    target = releases / version
    if target.exists() or Path(version).name != version or version in ("", ".", ".."):
        raise ValueError("Choose a new release version")
    with tempfile.TemporaryDirectory(prefix=".staging-", dir=releases) as directory:
        stage = Path(directory) / "output"
        stage.mkdir()
        coco = {key: {"categories": [{"id": i, "name": label} for i,label in enumerate(classes)],
                      "images": [], "annotations": []}
                for key in ("train", "dev", "calibration", "negative_eval")}
        ledger, verified, counts = [], {}, Counter()
        for asset in assets:
            aid = asset["asset_id"]
            content = Path(asset["candidate_path"])
            provenance = asset["provenance"]
            original = provenance["source_asset_id"]
            row = rows.get(original, {})
            data = content.read_bytes()
            sha = digest(data)
            md5 = base64.b64encode(hashlib.md5(data).digest()).decode()
            ok_license = bool(row.get("OriginalMD5") == md5 and row.get("License") == LICENSE
                              and row.get("Author") and row.get("OriginalLandingURL") and row.get("OriginalURL"))
            origin = "v1_locked" if asset["split_lock"] else (
                "v1_recovered" if (root.parent / "fixed_detector/images" / f"{original}.jpg").exists() else "new_public")
            review = reviews.get(aid, {})
            annotations = asset["annotations"]
            annotation_hash = digest(json.dumps(annotations, sort_keys=True, separators=(",",":")).encode())
            review_valid = review.get("content_sha256") == sha and review.get("annotation_sha256") == annotation_hash
            decision = review.get("decision") if review_valid else "REVIEW_REQUIRED"
            record = dict(asset_id=aid, source_asset_id=original, origin=origin, domain="public",
                          sha256=sha, source_provider=provenance["source_provider"], creator=row.get("Author"),
                          original_url=row.get("OriginalURL"), thumbnail_url=row.get("Thumbnail300KURL"),
                          landing_page=row.get("OriginalLandingURL"), license_url=row.get("License"),
                          byte_match="original_md5" if ok_license else "unverified",
                          eligible_license=ok_license, acquisition_time=None,
                          license_status="verified_cache_original" if ok_license else "unverified",
                          disposition="QUARANTINE" if decision == "QUARANTINE" or
                          (not ok_license and origin == "new_public") else "REVIEW_REQUIRED",
                          decision=decision, evidence=review.get("evidence") if review_valid else None)
            ledger.append(record)
            sides = [key for key, ids in split_ids.items() if aid in ids]
            side = partition_negative(asset) or (sides[0] if len(sides)==1 else "quarantine")
            if decision != "ACCEPT" or not ok_license or side == "quarantine":
                continue
            if sha != provenance["content_sha256"]:
                raise ValueError(f"{aid}: content digest mismatch")
            with Image.open(content) as img:
                img.load()
                w,h = img.size
            if [w,h] != [asset["width"],asset["height"]]:
                raise ValueError(f"{aid}: dimensions")
            if set(asset["class_ids"]) != {a["category_id"] for a in annotations}:
                raise ValueError(f"{aid}: class references")
            image_id = len(coco[side]["images"]) + 1
            label_lines = []
            for ann in annotations:
                x,y,bw,bh = ann["bbox"]
                category = ann["category_id"]
                if not (0 <= category < len(classes) and all(map(math.isfinite, (x,y,bw,bh)))
                        and x >= 0 and y >= 0 and bw > 0 and bh > 0 and x+bw <= w and y+bh <= h):
                    raise ValueError(f"{aid}: invalid COCO bbox")
                label_lines.append(f"{category} {(x+bw/2)/w:.12f} {(y+bh/2)/h:.12f} {bw/w:.12f} {bh/h:.12f}")
                coco[side]["annotations"].append(dict(id=len(coco[side]["annotations"])+1,
                    image_id=image_id, category_id=category, bbox=ann["bbox"], area=bw*bh, iscrowd=0))
            (stage / f"images/{side}").mkdir(parents=True, exist_ok=True)
            (stage / f"labels/{side}").mkdir(parents=True, exist_ok=True)
            dest = stage / f"images/{side}/{aid}.jpg"
            shutil.copyfile(content, dest)
            actual_sha = digest(dest.read_bytes())
            if actual_sha != sha:
                raise ValueError(f"{aid}: copy digest")
            (stage / f"labels/{side}/{aid}.txt").write_text("\n".join(label_lines))
            coco[side]["images"].append(dict(id=image_id, file_name=dest.name,width=w,height=h))
            record.update(split=side, disposition="PUBLISHED_REVIEWED", path=str(dest.relative_to(stage)))
            verified[aid] = (side, actual_sha, int(compute_phash(dest),16),
                             set(filter(None,(provenance.get("source_group_id"),provenance.get("capture_session_id")))))
            counts.update((side, c) for c in asset["class_ids"])
        for side, dataset in coco.items():
            present = {p.name for p in (stage / f"images/{side}").glob("*")}
            expected = {i["file_name"] for i in dataset["images"]}
            if present != expected or {p.stem for p in (stage / f"labels/{side}").glob("*")} != {Path(n).stem for n in expected}:
                raise ValueError("Physical manifest mismatch")
            (stage / f"instances_{side}.json").write_text(json.dumps(dataset))
        for left,right in product((x for x in verified.values() if x[0]=="train"),
                                  (x for x in verified.values() if x[0]=="dev")):
            if left[1]==right[1] or left[3]&right[3] or (left[2]^right[2]).bit_count()<=6:
                raise ValueError("Physical train/dev leakage")
        coverage = {}
        for cid,label in enumerate(classes):
            limits = cfg["acquisition_accounting"]["per_class"][label]
            coverage[label] = {side: {"count": counts[side,cid], "target":limits[f"target_{side}"],
                "gap":max(0,limits[f"target_{side}"]-counts[side,cid])} for side in ("train","dev")}
        enough = all(stat["gap"]==0 for c in coverage.values() for stat in c.values())
        report = dict(vision_data_integrity_gate="PASS", vision_experimental_train_gate="PASS" if enough else "FAIL",
                      dataset_release_gate="FAIL", real_domain_validation_pending=True,
                      release_status="EXPERIMENTAL" if enough else "REVIEWED_SUBSET_NOT_TRAINABLE",
                      physical={side:len(data["images"]) for side,data in coco.items()}, coverage=coverage,
                      semantic=dict(Counter(r["decision"] for r in ledger)),
                      matched_metadata=sum(bool(r["license_url"]) for r in ledger),
                      eligible_license=sum(r["eligible_license"] for r in ledger), hash_algorithm="dHash64")
        (stage/"manifest.json").write_text(json.dumps([r for r in ledger if "split" in r],ensure_ascii=False,indent=2))
        (stage/"review_ledger.json").write_text(json.dumps(ledger,ensure_ascii=False,indent=2))
        (stage/"report.json").write_text(json.dumps(report,indent=2))
        stage.rename(target)
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("version")
    parser.add_argument("--root", type=Path, default=ROOT)
    parser.add_argument("--metadata", type=Path, default=Path.home() / "fiftyone/open-images-v7")
    args = parser.parse_args()
    print(json.dumps(build(args.root,args.version,args.metadata),indent=2))
