"""Prioritize missing positive labels in official Open Images holdout partitions."""
import argparse
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
import csv
from functools import partial
import json
from pathlib import Path

from scripts.build_vision300_beta_fixture import perceptual
from scripts.stage_openimages_ingredients import acquire
from scripts.vision_siglip_expansion import digest, write

ROOT = Path("data/staging/vision-300-agile")
CLASS_NAMES = Path("data/staging/vision-100/oi-v7-class-descriptions.csv")
TARGETS = Path("data/vision/hybrid/vision300-targets-v1.json")
INVENTORY = Path("data/staging/vision-reevaluation/capability-inventory.jsonl")
ROSTER = Path("data/staging/vision-reevaluation/roster.jsonl")


def label_index(scope):
    names = defaultdict(set)
    for row in json.loads(TARGETS.read_text())["targets"]:
        names[row["labels"]["en"].casefold()].add(row["ingredient_id"])
    for row in map(json.loads, INVENTORY.read_text().splitlines()):
        for value in row.get("names", {}).get("en", []):
            names[value["name"].casefold()].add(row["ingredient_id"])
    # Open Images disambiguates the fruit from the mineral, while the
    # canonical ingredient name intentionally has no parenthetical qualifier.
    names["lime (fruit)"].add("lime")
    by_mid = {}
    with CLASS_NAMES.open() as stream:
        for mid, label in csv.reader(stream):
            keys = names[label.casefold()]
            if len(keys) == 1 and keys <= scope:
                by_mid[mid] = next(iter(keys))
    return by_mid


def plan(output, classes, missing, excluded_ids, excluded_groups, *, positive_priority=None, negative_priority=None,
         positive_quota=2, negative_quota=3, targeted_only=False):
    positive_priority = positive_priority or {}
    negative_priority = negative_priority or {}
    confusers = {key for setting in negative_priority.values() for key in setting["confusers"]}
    scope = set(classes) | confusers
    by_mid = label_index(scope)

    candidates = []
    for split, directory in (("test", ROOT / "openimages-test"), ("validation", ROOT / "openimages-validation")):
        labels = defaultdict(dict)
        with (directory / "human-labels.csv").open() as stream:
            for row in csv.DictReader(stream):
                key = by_mid.get(row["LabelName"])
                if (key and row["ImageID"] not in excluded_ids
                        and row["Source"] in {"verification", "crowdsource-verification"}
                        and row["Confidence"] in {"0", "0.0", "1", "1.0"}):
                    confidence = float(row["Confidence"])
                    stored = labels[row["ImageID"]].get(key, confidence)
                    labels[row["ImageID"]][key] = confidence if confidence == stored else None
        with (directory / "images.csv").open() as stream:
            for row in csv.DictReader(stream):
                known = labels.get(row["ImageID"])
                group = row["AuthorProfileURL"] or row["Author"]
                if (not known or not group or group in excluded_groups or not row["Author"]
                        or not row["OriginalLandingURL"] or not row["License"].replace(
                            "http://", "https://", 1).startswith("https://creativecommons.org/licenses/by/")):
                    continue
                present = sorted(k for k, v in known.items() if v == 1)
                absent = sorted(k for k, v in known.items() if v == 0)
                if not present and not set(absent).intersection(negative_priority):
                    continue
                candidates.append(dict(image_id=row["ImageID"], partition=split, source_group_id=group,
                                       path=f"images/{row['ImageID']}.jpg", creator=row["Author"],
                                       source_url=row["OriginalLandingURL"], license_url=row["License"],
                                       title=row["Title"], positive=present, known_absent=absent,
                                       original_url=row.get("OriginalURL", ""),
                                       thumbnail_url=row.get("Thumbnail300KURL", ""),
                                       complete_scene=False, annotation_source=f"Open Images V7 {split} human image labels",
                                       annotation_license="https://creativecommons.org/licenses/by/4.0/"))
    reserved = ROOT / "reserved-openimages-catalog.json"
    if reserved.exists() and (positive_priority or negative_priority):
        for row in json.loads(reserved.read_text()):
            if row["image_id"] in excluded_ids or row["source_group_id"] in excluded_groups:
                continue
            present = sorted(scope.intersection(row["positive"]))
            absent = sorted(negative_priority.keys() & set(row["known_absent"]))
            if present or absent:
                candidates.append(dict(row, positive=present, known_absent=absent))
    def food_title(row):
        title = (row.get("title") or "").casefold()
        ingredients = ("market", "grocery", "produce", "raw", "ingredient", "butcher", "harvest", "fillet")
        ambiguous = ("aquarium", "wildlife", "halloween", "illustration", "fried", "restaurant")
        return int(any(word in title for word in ingredients)) - int(any(word in title for word in ambiguous))

    positives = Counter()
    groups = set(excluded_groups)
    selection = []
    quotas = {key: 8 if key in missing else 5 for key in classes}
    pools = defaultdict(list)
    for row in candidates:
        for key in row["positive"]:
            pools[key].append(row)
    negative_pools = defaultdict(list)
    for row in candidates:
        for key in row["known_absent"]:
            if key in negative_priority:
                negative_pools[key].append(row)
    for priority in sorted({v["priority"] for v in negative_priority.values()} | set(positive_priority.values()), reverse=True):
        # Balance each priority tier between positive evidence and explicit absence.
        for key in sorted((k for k in positive_priority if positive_priority[k] == priority),
                          key=lambda k: (len(pools[k]), k)):
            for row in sorted(pools[key], key=lambda row: (-food_title(row), row["partition"] == "train", row["image_id"])):
                if positives[key] >= positive_quota:
                    break
                if row["source_group_id"] not in groups:
                    selection.append(row)
                    groups.add(row["source_group_id"])
                    positives.update(row["positive"])
        negatives = Counter(key for row in selection for key in row["known_absent"])
        for key, setting in sorted(negative_priority.items()):
            if setting["priority"] != priority:
                continue
            ranked = sorted(negative_pools[key], key=lambda row: (
                -len(set(row["positive"]).intersection(setting["confusers"])), row["image_id"]))
            for row in ranked:
                if negatives[key] >= negative_quota:
                    break
                if row["source_group_id"] not in groups:
                    selection.append(row)
                    groups.add(row["source_group_id"])
                    positives.update(row["positive"])
                    negatives.update(row["known_absent"])
    for key in sorted(() if targeted_only else classes, key=lambda x: (x not in missing, len(pools[x]), x)):
        ranked = sorted(pools[key], key=lambda row: (
            -len(set(row["positive"]) & missing), -len(row["known_absent"]), row["image_id"]))
        for row in ranked:
            if positives[key] >= quotas[key]:
                break
            if row["source_group_id"] in groups:
                continue
            selection.append(row)
            groups.add(row["source_group_id"])
            positives.update(row["positive"])
    write(output / "selection.json", selection)
    if positive_priority or negative_priority:
        write(output / "release-source-availability.json", {
            key: dict(positive=len(pools[key]), explicit_negative=len(negative_pools[key]))
            for key in sorted(positive_priority.keys() | negative_priority.keys())})
    return {key: len(pools[key]) for key in classes}


def download_reserved_original(row, output):
    import hashlib
    from io import BytesIO
    from urllib.parse import urlsplit
    from urllib.request import urlopen
    from PIL import Image

    target = output / row["path"]
    origin = target.with_suffix(".origin.json")
    if target.exists() and origin.exists():
        receipt = json.loads(origin.read_text())
        if digest(target) == receipt["sha256"]:
            return dict(row, **receipt)
    for url in (row.get("original_url"), row.get("thumbnail_url")):
        if not url:
            continue
        url = url.replace("http://", "https://", 1)
        parsed = urlsplit(url)
        if parsed.scheme != "https" or not parsed.hostname or not parsed.hostname.endswith(".staticflickr.com"):
            continue
        try:
            with urlopen(url, timeout=8) as response:
                resolved = urlsplit(response.geturl())
                if (resolved.scheme != "https" or not resolved.hostname
                        or not resolved.hostname.endswith(".staticflickr.com")):
                    continue
                payload = response.read(12 * 1024 * 1024 + 1)
            if len(payload) > 12 * 1024 * 1024:
                continue
            with Image.open(BytesIO(payload), formats=["JPEG"]) as image:
                width, height = image.size
                if width * height > 25_000_000:
                    continue
                image.verify()
            temporary = target.with_suffix(".part")
            temporary.write_bytes(payload)
            temporary.replace(target)
            receipt = dict(width=width, height=height, sha256=hashlib.sha256(payload).hexdigest(),
                           downloaded_from=url, status="staged_upstream_boxes",
                           derivative="Open Images metadata linked CC-BY Flickr image")
            write(origin, receipt)
            return dict(row, **receipt)
        except (OSError, ValueError, SyntaxError, Image.DecompressionBombError):
            continue
    return dict(row, status="download_error", reason="No available licensed original or thumbnail")


def download(row, output):
    if row["partition"] == "train" and row.get("original_url"):
        # The official S3 mirror does not cover this older train catalog.
        return download_reserved_original(row, output)
    result = acquire(row, output, split=row["partition"])
    if result["status"] == "download_error" and row.get("original_url"):
        return download_reserved_original(row, output)
    return result


def run(output, followup=False):
    work = ROOT / "bulk-02"
    current = json.loads((work / "results/assessment.json").read_text())
    cohort = json.loads((work / "cohort.json").read_text())
    classes = cohort["classes"]
    missing = {key for key, row in current["by_method"]["corroborated"].items() if not row.get("positive")}
    training = {row["sha256"]: row for row in cohort["rows"]}
    train_groups = {row["group"] for row in training.values()}
    old = [r for r in json.loads((ROOT / "openimages-validation/assets.json").read_text())
           if r["status"] == "validation_only"]
    if followup:
        queue = json.loads((ROOT / "next-coverage-queue.json").read_text())
        classes = sorted({r["ingredient_id"] for key in ("independent_evidence_needed",
                          "trained_with_heldout_positive") for r in queue[key]})
        missing = {r["ingredient_id"] for r in queue["independent_evidence_needed"]}
        training.update({row["sha256"]: row for row in
                         json.loads((ROOT / "bulk-03/cohort.json").read_text())["rows"]})
        train_groups = {row["group"] for row in training.values()}
        for directory in ("extended-holdout", "grocery-holdout", "grocery-holdout-plus"):
            old.extend(json.loads((ROOT / directory / "assets.json").read_text()))
    output.joinpath("images").mkdir(parents=True, exist_ok=True)
    pool_counts = plan(output, classes, missing, {r["image_id"] for r in old},
                       {r["source_group_id"] for r in old} | train_groups)
    selection = json.loads((output / "selection.json").read_text())
    print(f"selected {len(selection)} photos, new positive routes for {sum(bool(pool_counts[k]) for k in missing)}/{len(missing)} missing classes", flush=True)
    known_phashes = {r["phash"] for r in old}
    frozen = [ROSTER.parent / r["path"] for r in map(json.loads, ROSTER.read_text().splitlines())]
    frozen.extend(Path(p) for p in ("assortment-healthy-food-fridge(1).jpg", "arrangement-different-foods-organized-fridge.webp"))
    known_phashes.update(perceptual(p)[0] for p in frozen)
    known_hashes = set(training) | {r["sha256"] for r in old} | {digest(p) for p in frozen}
    phash_file = output / "training-phash.json"
    if phash_file.exists():
        index = json.loads(phash_file.read_text())
    else:
        index = (json.loads((ROOT / "extended-holdout/training-phash.json").read_text())
                 if followup else {})
    assets = output / "assets.json"
    verified = json.loads(assets.read_text()) if assets.exists() else []
    for record in verified:
        known_hashes.add(record["sha256"])
        known_phashes.add(record["phash"])
    completed = {r["image_id"] for r in verified}
    with ThreadPoolExecutor(max_workers=5) as pool:
        downloads = pool.map(partial(download, output=output),
                             [row for row in selection if row["image_id"] not in completed])
        for number, (sha, row) in enumerate(training.items()):
            if sha not in index:
                source = ROOT / "refreshed-source" / row["path"]
                if followup and not source.exists():
                    source = ROOT / "delta-source-03" / row["path"]
                index[sha] = perceptual(source)[0]
            if number % 500 == 0:
                write(phash_file, index)
                print(f"training isolation hashes {number}/{len(training)}", flush=True)
        write(phash_file, index)
        known_phashes.update(index.values())
        for row in downloads:
            if (row["status"] == "download_error" or row["sha256"] in known_hashes
                    or row["width"] * row["height"] > 25_000_000):
                continue
            phash = perceptual(output / row["path"])[0]
            if any((phash ^ previous).bit_count() <= 6 for previous in known_phashes):
                continue
            known_phashes.add(phash)
            known_hashes.add(row["sha256"])
            verified.append(dict(row, status="validation_only", phash=phash))
    write(assets, verified)
    counts = Counter(k for row in verified for k in row["positive"])
    write(output / "summary.json", dict(images=len(verified), missing_before=len(missing),
          recovered_positive_classes=sorted(missing & counts.keys()), positive=dict(counts),
          no_positive_route=sorted(k for k in missing if not pool_counts[k]), assets_sha256=digest(assets)))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--followup", action="store_true")
    args = parser.parse_args()
    run(args.output, followup=args.followup)
