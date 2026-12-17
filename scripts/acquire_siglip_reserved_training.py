"""Download weak training candidates from author groups reserved for training."""
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from functools import partial
import json

from scripts.report_vision100_coverage import rows
from scripts.stage_siglip_extended_holdout import ROOT, download


def acquire(output, targets, exclusions, report):
    catalog = ROOT / "reserved-openimages-training-catalog.json"
    if not catalog.exists():
        return 0
    known_ids, known_hashes, training_groups = set(), set(), set()
    for path in [*exclusions, output / "assets.jsonl"]:
        for row in rows(path):
            if row.get("image_id"):
                known_ids.add(row["image_id"])
            if row.get("sha256"):
                known_hashes.add(row["sha256"])
            if row.get("source_group_id"):
                training_groups.add(row["source_group_id"])
    held_groups = {
        row["source_group_id"]
        for path in [*ROOT.glob("cycle-*/holdout/assets.json"), *ROOT.glob("*/assets.json")]
        for row in json.loads(path.read_text())
        if row.get("status") == "validation_only"
    }
    selected = []
    counts = Counter()
    groups = held_groups | training_groups
    records = json.loads(catalog.read_text())
    for row in records:
        if row["image_id"] in known_ids or row["source_group_id"] in groups:
            continue
        eligible = set(row["train_targets"]) & targets
        if not eligible:
            continue
        key = min(eligible, key=lambda label: (counts[label], label))
        if counts[key] >= 30:
            continue
        groups.add(row["source_group_id"])
        counts[key] += 1
        selected.append(dict(row, ingredient_hint=key, source_asset_id="openimages-v7:" + row["image_id"]))
    (output / "images").mkdir(exist_ok=True)
    acquired = 0
    report(phase="acquiring_reserved_training", selected=len(selected), supported_targets=len(counts))
    with (output / "assets.jsonl").open("a", encoding="utf-8", buffering=1) as stream:
        with ThreadPoolExecutor(max_workers=8) as pool:
            for index, row in enumerate(pool.map(partial(download, output=output), selected), start=1):
                if row["status"] != "download_error" and row["sha256"] not in known_hashes:
                    known_hashes.add(row["sha256"])
                    stream.write(json.dumps(dict(row, status="staged_weak_presence", grade="Bronze"),
                                            ensure_ascii=False) + "\n")
                    acquired += 1
                if index % 20 == 0:
                    report(phase="acquiring_reserved_training", selected=len(selected),
                           supported_targets=len(counts), attempted=index, committed=acquired)
    return acquired
