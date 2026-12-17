"""Fit all eligible additive SigLIP heads from a shared content-addressed crop cache."""
import argparse
from time import monotonic
from collections import defaultdict
import hashlib
import json
from pathlib import Path
import sqlite3

import numpy as np
from PIL import Image, ImageOps

from scripts.vision_siglip_expansion import digest, write

PREPROCESS = "exif-rgb-pil-xywh-bicubic224-siglip-v1"


def balanced_calibration_groups(labels_by_group, minimum, salt):
    """Cover sparse labels in calibration while reserving fitting groups."""
    groups_by_label = defaultdict(set)
    for group, labels in labels_by_group.items():
        for label in labels:
            groups_by_label[label].add(group)
    eligible = {label for label, groups in groups_by_label.items() if len(groups) > minimum}
    remaining = {label: len(groups) for label, groups in groups_by_label.items()}
    coverage = set()
    calibration = set()
    for label in sorted(eligible, key=lambda key: (len(groups_by_label[key]), key)):
        if label in coverage:
            continue
        choices = [group for group in groups_by_label[label] if all(
            remaining[key] > minimum for key in labels_by_group[group] & eligible)]
        if not choices:
            continue
        group = min(choices, key=lambda key: (
            -len((labels_by_group[key] & eligible) - coverage),
            hashlib.sha256((salt + key).encode()).digest()))
        calibration.add(group)
        coverage.update(labels_by_group[group])
        for key in labels_by_group[group]:
            remaining[key] -= 1
    return calibration


def prepare(args):
    from scripts.build_vision300_beta_fixture import perceptual, safe_box

    baseline = json.loads(args.baseline.read_text())
    target_rows = json.loads(args.targets.read_text())["targets"]
    allowed = {r["ingredient_id"] for r in target_rows
               if r.get("evidence_requirement") != "ocr_or_gtin_corroboration_required"} - set(baseline["classes"])
    for existing in args.exclude_heads:
        allowed.difference_update(json.loads(existing.read_text())["classes"])
    independent = [args.roster.parent / json.loads(line)["path"] for line in args.roster.read_text().splitlines()]
    independent.extend(args.exclude)
    frozen_hashes = {digest(path) for path in independent}
    frozen_phashes = {perceptual(path)[0] for path in independent}
    reserved_groups = set()
    for manifest in args.validation:
        for record in json.loads(manifest.read_text()):
            if record["status"] == "validation_only":
                frozen_hashes.add(record["sha256"])
                frozen_phashes.add(record["phash"])
                reserved_groups.add(record["source_group_id"])
    partitions = {"fit": set(), "calibration": set()}
    all_rows = json.loads(args.source.read_text())
    reserved_groups.update(r["group"] for r in all_rows if r["split"] != "train")
    pending = []
    groups = defaultdict(lambda: defaultdict(set))
    assets_checked = 0
    candidates = []
    labels_by_group = defaultdict(set)
    for row in sorted(all_rows, key=lambda x: (x["group"], x["sha256"])):
        if (row["split"] != "train" or row["group"] in reserved_groups or row["sha256"] in frozen_hashes
                or not row.get("license") or not row.get("source_url")):
            continue
        boxes = [b for b in row["boxes"] if safe_box(b, *row["size"], allowed)]
        if not boxes:
            continue
        source = args.source.parent / row["path"]
        phash, size = perceptual(source)
        assets_checked += 1
        if assets_checked % 500 == 0:
            print(f"audited {assets_checked} source images", flush=True)
        if tuple(row["size"]) != size or any((phash ^ p).bit_count() <= 6 for p in frozen_phashes):
            continue
        candidates.append((row, phash, boxes))
        labels_by_group[row["group"]].update(box["ingredient_id"] for box in boxes)
    calibration_groups = balanced_calibration_groups(labels_by_group, args.fit_groups, args.split_salt) if args.balanced_groups else None
    for row, phash, boxes in candidates:
        bucket = int(hashlib.sha256((args.split_salt + row["group"]).encode()).hexdigest()[:8], 16)
        calibrate = row["group"] in calibration_groups if calibration_groups is not None else bucket % 5 == 0
        split = "calibration" if calibrate else "fit"
        other = "fit" if split == "calibration" else "calibration"
        if any((phash ^ p).bit_count() <= 6 for p in partitions[other]):
            continue
        partitions[split].add(phash)
        weight = row.get("weight", {"Gold": 1.0, "Silver": .5}.get(row["grade"], .2))
        for box in boxes:
            label = box["ingredient_id"]
            groups[label][split].add(row["group"])
            pending.append(dict(path=row["path"], sha256=row["sha256"], size=row["size"], group=row["group"],
                                grade=row["grade"], weight=weight, split=split, label=label, bbox=box["bbox"],
                                box_id=box["id"], license=row["license"], source_url=row["source_url"],
                                known_absent=row.get("verified_absent", [])))
    classes = [r["ingredient_id"] for r in target_rows
               if len(groups[r["ingredient_id"]]["fit"]) >= args.fit_groups and groups[r["ingredient_id"]]["calibration"]]
    class_set = set(classes)
    selected = [r for r in pending if r["label"] in class_set]
    if not selected:
        raise ValueError("No class has disjoint fit and calibration evidence")
    args.output.mkdir(parents=True, exist_ok=True)
    write(args.output / "cohort.json", dict(classes=classes, rows=selected, source_sha256=digest(args.source),
          baseline_sha256=digest(args.baseline), encoder_sha256=baseline["weights_sha256"],
          preprocessing=PREPROCESS, class_group_counts={
              k: {s: len(g) for s, g in groups[k].items()} for k in classes}))


def key(sha, box):
    return hashlib.sha256(json.dumps([sha, [float(x) for x in box]], separators=(",", ":")).encode()).hexdigest()


def open_cache(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(path)
    connection.execute("PRAGMA journal_mode=WAL")
    connection.execute("CREATE TABLE IF NOT EXISTS features (key TEXT PRIMARY KEY, vector BLOB NOT NULL)")
    return connection


def migrate(connection, folders, encoder_sha):
    imported = 0
    for folder in folders:
        if not (folder / "cohort.json").exists():
            continue
        old = json.loads((folder / "cohort.json").read_text())
        if old["encoder_sha256"] != encoder_sha:
            continue
        for offset in range(0, len(old["rows"]), 8):
            rows = old["rows"][offset:offset+8]
            name = hashlib.sha256(json.dumps(rows, sort_keys=True).encode()).hexdigest()
            cached = folder / "results/features" / f"{name}.npy"
            if not cached.exists():
                continue
            values = np.load(cached, allow_pickle=False)
            if values.shape != (len(rows), 768) or not np.isfinite(values).all():
                raise ValueError(f"Invalid previous feature array: {cached}")
            with connection:
                imported += connection.executemany("INSERT OR IGNORE INTO features VALUES (?,?)", [
                    (key(r["sha256"], r["box"]["bbox"]), np.asarray(v, dtype="<f4").tobytes())
                    for r, v in zip(rows, values, strict=True)]).rowcount
    return imported


def fit(args):
    from contextlib import closing, nullcontext
    import fcntl

    from backend.app.vision.providers.siglip2 import session, unit_vectors

    cohort = json.loads(args.cohort.read_text())
    encoder_sha = digest(args.encoder)
    if encoder_sha != cohort["encoder_sha256"] or cohort["preprocessing"] != PREPROCESS:
        raise ValueError("Frozen encoder or preprocessing changed")
    rows = cohort["rows"]
    lookup = {key(r["sha256"], r["bbox"]): r for r in rows}
    keys = list(lookup)
    args.output.mkdir(parents=True, exist_ok=True)
    with closing(open_cache(args.cache / f"{encoder_sha}-{PREPROCESS}.sqlite")) as cache:
        cached_keys = {row[0] for row in cache.execute("SELECT key FROM features")}
        needs_gpu_lock = args.gpu_lock is not None and not cached_keys.issuperset(keys)
        with args.gpu_lock.open("a") if needs_gpu_lock else nullcontext() as gpu:
            if gpu is not None:
                fcntl.flock(gpu, fcntl.LOCK_EX)
            imported = 0
            if not cached_keys.issuperset(keys):
                imported = migrate(cache, args.migrate, encoder_sha)
                # A preceding job can fill entries while this job waits on the lock.
                cached_keys = {row[0] for row in cache.execute("SELECT key FROM features")}
            missing = [k for k in keys if k not in cached_keys]
            print(f"unique={len(keys)} cache_hits={len(keys)-len(missing)} migrated={imported}", flush=True)
            encoder_seconds = 0
            if missing:
                import torch

                if not torch.cuda.is_available():
                    raise RuntimeError("CUDA unavailable")
                model = session(args.encoder, 2, ["CUDAExecutionProvider", "CPUExecutionProvider"])
                if model.get_providers()[0] != "CUDAExecutionProvider":
                    raise RuntimeError("CUDA provider did not initialize")
            for offset in range(0, len(missing), 12):
                batch = missing[offset:offset+12]
                pixels = []
                for item in batch:
                    record = lookup[item]
                    path = args.images / record["path"]
                    if digest(path) != record["sha256"]:
                        raise ValueError(f"Image hash mismatch: {path}")
                    x, y, w, h = record["bbox"]
                    with Image.open(path) as raw:
                        image = ImageOps.exif_transpose(raw).convert("RGB")
                        if image.size != tuple(record["size"]):
                            raise ValueError(f"Image geometry changed: {path}")
                        with image.crop((x, y, x + w, y + h)) as crop:
                            pixels.append(np.asarray(crop.resize((224, 224), Image.Resampling.BICUBIC), dtype=np.float32))
                tensor = (np.stack(pixels) / 127.5 - 1).transpose(0, 3, 1, 2)
                start = monotonic()
                result = unit_vectors(model.run(["pooler_output"], {"pixel_values": tensor})[0])
                encoder_seconds += monotonic() - start
                with cache:
                    cache.executemany("INSERT OR IGNORE INTO features VALUES (?,?)", [
                        (k, np.asarray(v, dtype="<f4").tobytes()) for k, v in zip(batch, result, strict=True)])
                if offset % 120 == 0:
                    print(f"encoded {min(offset+12, len(missing))}/{len(missing)} uncached crops", flush=True)
            data = np.stack([np.frombuffer(cache.execute("SELECT vector FROM features WHERE key=?", (k,)).fetchone()[0],
                                           dtype="<f4") for k in keys])
            if missing:
                del model
            write(args.output / "feature-cache.json",
                  dict(cohort_sha256=digest(args.cohort), computed=len(missing),
                       cache_hits=len(keys) - len(missing), encoder_wall_seconds=round(encoder_seconds, 6)))
    index = {k: i for i, k in enumerate(keys)}
    features = data[[index[key(r["sha256"], r["bbox"])] for r in rows]]
    classes = cohort["classes"]
    y = np.array([classes.index(r["label"]) for r in rows])
    fitting = np.array([r["split"] == "fit" for r in rows])
    weights = np.array([r["weight"] for r in rows])
    vectors = unit_vectors(np.array([
        np.average(features[fitting & (y == i)], weights=weights[fitting & (y == i)], axis=0)
        for i in range(len(classes))], dtype=np.float32))
    scores = features[~fitting] @ vectors.T
    truth = y[~fitting]
    calibration = [r for r in rows if r["split"] == "calibration"]
    floors = []
    outcomes = {}
    for i, label in enumerate(classes):
        positives = scores[truth == i, i]
        negatives = scores[[label in r["known_absent"] for r in calibration], i]
        floor = float(np.quantile(positives, .25))
        if negatives.size:
            floor = max(floor, float(negatives.max()) + .01)
        floors.append(floor)
        outcomes[label] = dict(fit=int((fitting & (y == i)).sum()), calibration_positive=len(positives),
                               calibration_explicit_negative=len(negatives), floor=floor,
                               calibration_top1=int((scores[truth == i].argmax(axis=1) == i).sum()))
    model_path = args.output / "bulk-heads.npz"
    with model_path.with_suffix(".tmp").open("wb") as stream:
        np.savez(stream, vectors=vectors, floors=np.asarray(floors))
    model_path.with_suffix(".tmp").replace(model_path)
    write(args.output / "fit.json", dict(cohort_sha256=digest(args.cohort), encoder_sha256=encoder_sha,
          model_sha256=digest(model_path), classes=classes,
          backend="CUDAExecutionProvider" if missing else "cached_features",
          samples=len(rows), unique_crops=len(keys), migrated_features=imported, cache_hits=len(keys)-len(missing),
          encoder_wall_seconds=round(encoder_seconds, 6),
          computed=len(missing), cache_reuse=(len(keys)-len(missing))/len(keys), by_class=outcomes,
          calibration_top1=float((scores.argmax(axis=1) == truth).mean())))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    prep = commands.add_parser("prepare")
    for option in ("source", "targets", "baseline", "roster", "output"):
        prep.add_argument(f"--{option}", type=Path, required=True)
    prep.add_argument("--validation", action="append", type=Path, default=[])
    prep.add_argument("--exclude-heads", action="append", type=Path, default=[])
    prep.add_argument("--split-salt", default="")
    prep.add_argument("--exclude", type=Path, nargs="*", default=[])
    prep.add_argument("--balanced-groups", action="store_true")
    prep.add_argument("--fit-groups", type=int, choices=(2, 3), default=3)
    train = commands.add_parser("fit")
    for option in ("cohort", "images", "encoder", "output", "cache"):
        train.add_argument(f"--{option}", type=Path, required=True)
    train.add_argument("--migrate", type=Path, nargs="*", default=[])
    train.add_argument("--gpu-lock", type=Path)
    args = parser.parse_args()
    {"prepare": prepare, "fit": fit}[args.command](args)


if __name__ == "__main__":
    main()
