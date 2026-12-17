"""Freeze licensed Open Images validation photos with explicit positive and negative labels."""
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
VALIDATION = ROOT / "openimages-validation"


def collect(batches, limit):
    cohorts = [json.loads((ROOT / f"batch-{batch}/cohort.json").read_text()) for batch in batches]
    targets = json.loads(Path("data/vision/hybrid/vision300-targets-v1.json").read_text())["targets"]
    classes = {key for cohort in cohorts for key in cohort["classes"]}
    match = defaultdict(list)
    for row in targets:
        match[row["labels"]["en"].casefold()].append(row["ingredient_id"])
    names = {name: keys[0] for name, keys in match.items() if len(keys) == 1 and keys[0] in classes}
    with Path("data/staging/vision-100/oi-v7-class-descriptions.csv").open() as stream:
        mapping = {mid: names[label.casefold()] for mid, label in csv.reader(stream) if label.casefold() in names}
    selection = VALIDATION / "selection.json"
    excluded = [row for cohort in cohorts for row in cohort["rows"]]
    groups = {r["group"] for r in excluded}
    excluded_hashes = {r["sha256"] for r in excluded}
    for cohort in cohorts:
        excluded_hashes.update(cohort["independent_sha256"])
    excluded_phashes = {r["phash"] for r in excluded}
    if not selection.exists():
        annotations = defaultdict(dict)
        with (VALIDATION / "human-labels.csv").open() as stream:
            for row in csv.DictReader(stream):
                key = mapping.get(row["LabelName"])
                if key is not None and row["Confidence"] in {"0", "1", "0.0", "1.0"}:
                    annotations[row["ImageID"]][key] = float(row["Confidence"]) == 1
        positives, negatives = Counter(), Counter()
        candidates = []
        with (VALIDATION / "images.csv").open() as stream:
            for row in csv.DictReader(stream):
                label = annotations.get(row["ImageID"])
                group = row["AuthorProfileURL"] or row["Author"]
                if (not label or not group or group in groups or not row["Author"] or not row["OriginalLandingURL"]
                        or not row["License"].replace("http://", "https://", 1).startswith(
                            "https://creativecommons.org/licenses/by/")):
                    continue
                present = sorted(key for key, value in label.items() if value)
                absent = sorted(key for key, value in label.items() if not value)
                candidates.append(dict(image_id=row["ImageID"], source_group_id=group,
                                       path=f"images/{row['ImageID']}.jpg", creator=row["Author"],
                                       source_url=row["OriginalLandingURL"], license_url=row["License"],
                                       positive=present, known_absent=absent, complete_scene=False,
                                       annotation_source="Open Images V7 validation human image labels",
                                       annotation_license="https://creativecommons.org/licenses/by/4.0/"))
        chosen = []
        for record in sorted(candidates, key=lambda row: (-len(row["positive"]), row["image_id"])):
            if (record["source_group_id"] in groups
                    or not any(positives[key] < 4 for key in record["positive"])
                    and not any(negatives[key] < 3 for key in record["known_absent"])):
                continue
            groups.add(record["source_group_id"])
            positives.update(record["positive"])
            negatives.update(record["known_absent"])
            chosen.append(record)
            if len(chosen) == limit:
                break
        write(selection, chosen)
    assets = VALIDATION / "assets.json"
    VALIDATION.joinpath("images").mkdir(exist_ok=True)
    records = json.loads(assets.read_text()) if assets.exists() else []
    by_id = {r["image_id"]: r for r in records}
    for existing in records:
        if existing["status"] == "validation_only":
            excluded_hashes.add(existing["sha256"])
            excluded_phashes.add(existing["phash"])
    pending = [r for r in json.loads(selection.read_text()) if r["image_id"] not in by_id]
    with ThreadPoolExecutor(max_workers=4) as pool:
        for record in pool.map(partial(acquire, directory=VALIDATION, split="validation"), pending):
            if record["status"] != "download_error":
                phash, _ = perceptual(VALIDATION / record["path"])
                if (record["sha256"] in excluded_hashes
                        or any((phash ^ x).bit_count() <= 6 for x in excluded_phashes)):
                    record["status"] = "excluded_overlap"
                else:
                    record.update(status="validation_only", phash=phash)
                    excluded_hashes.add(record["sha256"])
                    excluded_phashes.add(phash)
                records.append(record)
    write(assets, records)
    verified = [r for r in records if r["status"] == "validation_only"]
    write(VALIDATION / "summary.json", dict(assets_sha256=digest(assets), batches=batches,
          images=len(verified), positive=dict(Counter(k for r in verified for k in r["positive"])),
          known_absent=dict(Counter(k for r in verified for k in r["known_absent"])),
          rejected_overlap=sum(r["status"] == "excluded_overlap" for r in records)))
    print(VALIDATION / "summary.json")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--batches", nargs="+", required=True)
    parser.add_argument("--limit", type=int, default=120)
    args = parser.parse_args()
    collect(args.batches, args.limit)
