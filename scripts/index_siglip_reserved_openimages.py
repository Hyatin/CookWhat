"""Index a reserved, project-independent slice of the licensed Open Images catalog."""
from collections import Counter, defaultdict
import csv
import hashlib
import sys
import json
from pathlib import Path

from scripts.report_vision100_coverage import rows
from scripts.stage_siglip_extended_holdout import ROOT, TARGETS, label_index
from scripts.vision_siglip_expansion import write

P = Path("data/staging/vision-100")
LABELS = P / "beta-production/oidv7-human-labels.csv"
METADATA = ROOT / "openimages-train-all.csv"
INDEX = ROOT / "reserved-openimages-catalog.json"
TRAIN_INDEX = ROOT / "reserved-openimages-training-catalog.json"


def add_original_urls():
    indexed = {row["image_id"]: row for row in json.loads(INDEX.read_text())}
    with METADATA.open() as stream:
        fields = next(csv.reader([next(stream)]))
        for line in stream:
            target = indexed.get(line[:16])
            if target:
                row = dict(zip(fields, next(csv.reader([line]))))
                target["original_url"] = row.get("OriginalURL", "")
                target["thumbnail_url"] = row.get("Thumbnail300KURL", "")
    write(INDEX, list(indexed.values()))


def main(expand=False):
    scope = {row["ingredient_id"] for row in json.loads(TARGETS.read_text())["targets"]}
    mapping = label_index(scope)
    known_ids = set()
    known_groups = set()
    for path in [*P.glob("*/assets.jsonl"), *Path("data/staging/hybrid-scale").glob("*/assets.jsonl"),
                 *P.glob("teacher-wave-*/reference.jsonl")]:
        for row in rows(path):
            if row.get("image_id"):
                known_ids.add(row["image_id"])
            if row.get("source_group_id"):
                known_groups.add(row["source_group_id"])
    retained = json.loads(INDEX.read_text()) if expand and INDEX.exists() else []
    retained_training = json.loads(TRAIN_INDEX.read_text()) if expand and TRAIN_INDEX.exists() else []
    reserved_training_groups = {row["source_group_id"] for row in retained_training}
    known_ids.update(row["image_id"] for row in retained + retained_training)
    existing_groups = {row["source_group_id"] for row in retained} | known_groups
    if expand:
        for path in [*ROOT.glob("cycle-*/holdout/assets.json"), *ROOT.glob("*/assets.json")]:
            existing_groups.update(row["source_group_id"] for row in json.loads(path.read_text())
                                   if row.get("status") == "validation_only")
        from scripts.vision_siglip_cycle import fits
        fitted = set().union(*(json.loads(path.read_text())["classes"] for path in fits("cycle-999")))
        remaining = {row["ingredient_id"] for row in json.loads(TARGETS.read_text())["targets"]
                     if row["ingredient_id"] not in fitted and row.get("evidence_requirement") !=
                     "ocr_or_gtin_corroboration_required"}
    else:
        remaining = set()
    prefixes = "456789abcdef" if expand else "0123"
    counts = Counter()
    pending = defaultdict(dict)
    print(f"Indexing reserved images against {len(known_ids)} historical IDs and {len(known_groups)} source groups", flush=True)
    with LABELS.open() as stream:
        next(stream)
        for line in stream:
            image, method, mid, score = line.rstrip().split(",")
            label = mapping.get(mid)
            if (not label or image[0] not in prefixes or image in known_ids or
                    method not in {"verification", "crowdsource-verification"}
                    or score not in {"0", "0.0", "1", "1.0"}):
                continue
            sign = score.startswith("1")
            if counts[label, sign] >= 1800:
                continue
            current = pending[image]
            if label in current and current[label] != sign:
                current[label] = None
                continue
            if label not in current:
                current[label] = sign
                counts[label, sign] += 1
    print(f"Label index has {len(pending)} image IDs. Resolving license and attribution.", flush=True)
    result = list(retained)
    train = list(retained_training)
    with METADATA.open() as stream:
        fields = next(csv.reader([next(stream)]))
        for line in stream:
            image = line[:16]
            known = pending.get(image)
            if not known:
                continue
            values = next(csv.reader([line]))
            row = dict(zip(fields, values))
            group = row.get("AuthorProfileURL") or row.get("Author")
            license_url = row.get("License", "").replace("http://", "https://", 1)
            if (not group or group in known_groups or not row.get("Author") or not row.get("OriginalLandingURL")
                    or not license_url.startswith("https://creativecommons.org/licenses/by/")):
                continue
            positive = sorted(k for k, v in known.items() if v is True)
            absent = sorted(k for k, v in known.items() if v is False)
            if not positive and not absent:
                continue
            record = dict(image_id=image, partition="train", source_group_id=group,
                               path=f"images/{image}.jpg", creator=row["Author"], source_url=row["OriginalLandingURL"],
                               license_url=license_url, title=row.get("Title", ""), positive=positive, known_absent=absent,
                               original_url=row.get("OriginalURL", ""), thumbnail_url=row.get("Thumbnail300KURL", ""),
                               complete_scene=False, annotation_source="Project-reserved Open Images V7 human image labels",
                               annotation_license="https://creativecommons.org/licenses/by/4.0/")
            training_group = (group in reserved_training_groups or
                              (group not in existing_groups and hashlib.sha256(group.encode()).digest()[0] < 100))
            if training_group:
                keys = sorted(remaining.intersection(positive))
                if keys:
                    train.append(dict(record, train_targets=keys))
            else:
                result.append(record)
    if expand:
        write(TRAIN_INDEX, train)
    write(INDEX, result)
    print(json.dumps(dict(records=len(result), training_routes=len(train), positive_classes=len({k for r in result for k in r["positive"]}),
                          known_negative_classes=len({k for r in result for k in r["known_absent"]}))), flush=True)


if __name__ == "__main__":
    add_original_urls() if "--add-original-urls" in sys.argv else main(expand="--expand" in sys.argv)
