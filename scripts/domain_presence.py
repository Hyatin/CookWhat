"""Validate audited samples, cache frozen embeddings, fit heads, and score a sealed test set."""
import argparse
import hashlib
import json
import sys
from pathlib import Path

import numpy as np

from evaluate_open_vocab import metrics

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
VOCABULARY = json.loads((ROOT / "data/vision/domain_classes.json").read_text())
CLASSES = tuple(VOCABULARY)
SPLITS = ("train", "calibration", "test")


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def write(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n")


def historical_index():
    from backend.app.vision.fixed_detector_v2.hashing import compute_phash

    vision = ROOT / "data/vision"
    paths = {}
    for name in ("eval-v1.json", "eval-quality-v2.json"):
        for row in json.loads((vision / "open_vocab" / name).read_text()):
            paths[ROOT / row["path"]] = row["sha256"]
    network = vision / "network_benchmark"
    for row in json.loads((network / "manifest.json").read_text())["images"]:
        if row.get("downloaded") and row.get("local_path") and row.get("sha256"):
            paths[network / row["local_path"]] = row["sha256"]
    records = {}
    for path, expected in paths.items():
        if digest(path) != expected:
            raise ValueError(f"Historical asset changed: {path}")
        records[expected] = compute_phash(path)
    return records


def verify(manifest, frozen, split, pilot=False):
    from backend.app.vision.fixed_detector_v2.hashing import compute_phash

    rows = json.loads(manifest.read_text())
    seen = [{}, {}, {}]
    hashes = []
    paths = []
    scenes = {key: set() for key in CLASSES}
    instances = {key: set() for key in CLASSES}
    multi, negative = set(), set()
    for row in rows:
        path = (manifest.parent / row["path"]).resolve()
        labels = row["labels"]
        if (row["split"] != split or len(set(labels)) != len(labels)
                or not set(labels) <= set(CLASSES) or not path.is_relative_to(manifest.parent.resolve())
                or row.get("rights_verified") is not True or row.get("labels_complete") is not True
                or any(not row.get(k) for k in ("instance", "scene", "asset", "source", "license", "license_url", "creator", "reviewer"))
                or row.get("domain") not in {"kitchen", "grocery", "public"}
                or (not pilot and split == "test" and row["domain"] != "kitchen")):
            raise ValueError(f"Invalid reviewed {split} row: {row.get('path')}")
        sha = digest(path)
        if sha in frozen or sha != row["sha256"]:
            raise ValueError(f"Historical asset or invalid SHA: {path}")
        phash = compute_phash(path)
        if any((int(phash, 16) ^ int(old, 16)).bit_count() <= 6 for old in frozen.values()):
            raise ValueError(f"Near duplicate of historical asset: {path}")
        for value, bucket in zip((row["instance"], row["scene"], row["asset"]), seen):
            bucket[value] = True
        hashes.append((sha, phash))
        paths.append(path)
        for key in labels:
            scenes[key].add(row["scene"])
            instances[key].add(row["instance"])
        if len(labels) >= 2:
            multi.add(row["scene"])
        if not labels:
            negative.add(row["scene"])
    if len({sha for sha, _ in hashes}) != len(hashes):
        raise ValueError(f"Duplicate byte-identical samples in {split}")
    budgets = {"train": 3, "calibration": 2, "test": 3} if pilot else {"train": 50, "calibration": 10, "test": 20}
    minimum = budgets[split]
    coverage = {key: min(len(scenes[key]), len(instances[key])) for key in CLASSES}
    gaps = {key: minimum - n for key, n in coverage.items() if n < minimum}
    if gaps or (not pilot and split == "test" and (len(multi) < 100 or len(negative) < 100)):
        raise ValueError(f"{split} coverage: gaps={gaps}; distinct multi={len(multi)}, negative={len(negative)}")
    return rows, paths, [list(bucket) for bucket in seen], hashes


def disjoint(index, other):
    if any(set(a) & set(b) for a, b in zip(index["groups"], other["groups"])):
        raise ValueError("Physical instance, asset or scene spans splits")
    reference = [(sha, int(phash, 16)) for sha, phash in other["hashes"]]
    for sha, phash in index["hashes"]:
        value = int(phash, 16)
        if any(sha == old or (value ^ old_hash).bit_count() <= 6 for old, old_hash in reference):
            raise ValueError("Exact or perceptual cross-split duplicate")


def extract(args):
    import torch  # Load the CUDA/cuDNN libraries shared with ORT.

    from backend.app.vision.jobs import prepare_photo
    from backend.app.vision.providers.siglip2 import SiglipVision

    rows, paths, groups, hashes = verify(args.manifest, json.loads(args.frozen.read_text()), args.split, bool(args.pilot_classes))
    index = dict(pilot=bool(args.pilot_classes), split=args.split, manifest_sha256=digest(args.manifest), frozen_sha256=digest(args.frozen),
                 encoder_sha256=digest(args.encoder), classes=CLASSES, groups=groups, hashes=hashes)
    if not torch.cuda.is_available():
        raise RuntimeError("WSL CUDA device is unavailable")
    model = SiglipVision(args.encoder, providers=("CUDAExecutionProvider", "CPUExecutionProvider"))
    if "CUDAExecutionProvider" not in model.model.get_providers():
        raise RuntimeError("WSL CUDAExecutionProvider did not initialize")
    features = []
    for path in paths:
        with prepare_photo(path.read_bytes()) as image:
            features.append(model.embedding(image))
    targets = np.asarray([[key in row["labels"] for key in CLASSES] for row in rows], dtype=np.float32)
    np.savez(args.output, features=np.asarray(features), targets=targets)
    index["cache_sha256"] = digest(args.output)
    write(args.output.with_suffix(".json"), index)


def cache(path, split):
    index = json.loads(path.with_suffix(".json").read_text())
    if (index.get("pilot", False) != (len(CLASSES) < 50) or index["split"] != split or tuple(index["classes"]) != CLASSES
            or index["cache_sha256"] != digest(path)):
        raise ValueError(f"Invalid {split} cache")
    with np.load(path, allow_pickle=False) as data:
        return index, data["features"], data["targets"]


def thresholds(scores, targets):
    result = []
    for column, actual in zip(scores.T, targets.T):
        best = (0, None)
        for threshold in sorted(set(column), reverse=True):
            predicted = column >= threshold
            tp = int(np.count_nonzero(predicted & (actual == 1)))
            if tp >= 3 and tp / predicted.sum() >= .90:
                f1 = 2 * tp / (predicted.sum() + actual.sum())
                if f1 > best[0]:
                    best = (f1, float(threshold))
        result.append(best[1])
    return result


def score(scores, targets, cutoffs):
    accepted = scores >= np.asarray([np.inf if t is None else t for t in cutoffs])
    truths = [{k for k, label in zip(CLASSES, row) if label} for row in targets]
    predictions = [{k for k, accept in zip(CLASSES, row) if accept} for row in accepted]
    result = metrics(truths, predictions, CLASSES)
    for value in result["per_class"].values():
        value["support"] = value["tp"] + value["fn"]
    result["rejected_images"] = int(np.sum(~accepted.any(axis=1)))
    result["rejection_rate"] = result["rejected_images"] / len(truths)
    return result


def fit(args):
    import torch
    from torch import nn
    from backend.app.vision.providers.presence_head import PresenceHead

    train, x, y = cache(args.train, "train")
    calibration, cx, cy = cache(args.calibration, "calibration")
    disjoint(train, calibration)
    if any(train[k] != calibration[k] for k in ("encoder_sha256", "frozen_sha256")):
        raise ValueError("Training and calibration use different assets or encoders")
    if digest(args.encoder) != train["encoder_sha256"] or not torch.cuda.is_available():
        raise ValueError("Expected the frozen encoder and WSL CUDA device")
    if args.encoder.resolve().parent != args.output.resolve():
        raise ValueError("Output directory must contain the pinned encoder")
    args.output.mkdir(parents=True, exist_ok=True)
    inputs, labels = (torch.as_tensor(a, device="cuda") for a in (x, y))
    weights = ((len(labels) - labels.sum(0)) / labels.sum(0)).clamp(1, 25).sqrt()
    loss = nn.BCEWithLogitsLoss(pos_weight=weights)
    results = {}
    for name in ("linear", "mlp"):
        torch.manual_seed(20261205)
        if name == "linear":
            model = nn.Sequential(nn.Linear(768, len(CLASSES)))
        else:
            model = nn.Sequential(nn.Linear(768, 128), nn.ReLU(), nn.Dropout(.15), nn.Linear(128, len(CLASSES)))
        model.cuda()
        optimizer = torch.optim.AdamW(model.parameters(), lr=.003, weight_decay=.01)
        for _ in range(60):
            for batch in torch.randperm(len(labels), device="cuda").split(128):
                optimizer.zero_grad(set_to_none=True)
                loss(model(inputs[batch]), labels[batch]).backward()
                optimizer.step()
        arrays = {key: value.detach().cpu().numpy() for key, value in model[-1].named_parameters()}
        if name == "mlp":
            arrays.update({f"hidden_{key}": value.detach().cpu().numpy()
                           for key, value in model[0].named_parameters()})
        path = args.output / f"{name}.npz"
        np.savez(path, **arrays)
        scores = PresenceHead(path, len(CLASSES)).scores(cx)
        cutoffs = thresholds(scores, cy)
        results[name] = dict(metrics=score(scores, cy, cutoffs), cutoffs=cutoffs, head=path.name, head_sha256=digest(path))
    name = max(results, key=lambda key: results[key]["metrics"]["macro_f1"])
    from backend.app.vision.providers.siglip2 import encode_prompts, session

    vectors = encode_prompts(session(args.text, 2), args.tokenizer,
                             [VOCABULARY[key]["prompt"] for key in CLASSES])
    baseline_path = args.output / "zero-shot.npy"
    np.save(baseline_path, vectors)
    baseline_scores = cx @ vectors.T
    baseline_thresholds = thresholds(baseline_scores, cy)
    baseline = dict(cutoffs=baseline_thresholds, vector_sha256=digest(baseline_path),
                    text_sha256=digest(args.text), tokenizer_sha256=digest(args.tokenizer),
                    metrics=score(baseline_scores, cy, baseline_thresholds))
    selected = results[name]
    write(args.output / "comparison.json", dict(pilot=bool(args.pilot_classes), selected=name, candidates=results, train=train, calibration=calibration, baseline=baseline))
    write(args.output / "manifest.json", dict(format="supervised-v1", classes=CLASSES, weights=args.encoder.name,
          weights_sha256=train["encoder_sha256"], thresholds=dict(zip(CLASSES, selected["cutoffs"])),
          head=selected["head"], head_sha256=selected["head_sha256"]))


def evaluate(args):
    from backend.app.vision.providers.presence_head import PresenceHead

    test, x, y = cache(args.test, "test")
    lock = json.loads((args.output / "comparison.json").read_text())
    for name in ("train", "calibration"):
        disjoint(test, lock[name])
        if any(test[k] != lock[name][k] for k in ("encoder_sha256", "frozen_sha256")):
            raise ValueError("Test uses different assets or encoder")
    chosen = lock["candidates"][lock["selected"]]
    path = args.output / chosen["head"]
    if digest(path) != chosen["head_sha256"]:
        raise ValueError("Selected weights changed")
    result = score(PresenceHead(path, len(CLASSES)).scores(x), y, chosen["cutoffs"])
    release_quality = (not args.pilot_classes and result["micro"]["precision"] >= .90 and result["micro"]["recall"] >= .80
                       and result["macro_f1"] >= .80
                       and all(value is not None for value in chosen["cutoffs"]))
    baseline_path = args.output / "zero-shot.npy"
    if digest(baseline_path) != lock["baseline"]["vector_sha256"]:
        raise ValueError("Baseline prompt vectors changed")
    baseline = score(x @ np.load(baseline_path, allow_pickle=False).T, y, lock["baseline"]["cutoffs"])
    write(args.output / "held-out.json", dict(pilot=bool(args.pilot_classes), selected=lock["selected"], metrics=result, zero_shot=baseline,
          quality_pass=release_quality, manifest_sha256=test["manifest_sha256"],
          comparison_sha256=digest(args.output / "comparison.json")))


def main():
    global CLASSES
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pilot-classes", type=Path, help="JSON array of 10–15 canonical IDs (diagnostic only)")
    commands = parser.add_subparsers(dest="command", required=True)
    frozen = commands.add_parser("historical-index")
    frozen.add_argument("output", type=Path)
    validation = commands.add_parser("validate")
    for key in ("directory", "frozen"):
        validation.add_argument(key, type=Path)
    extraction = commands.add_parser("extract")
    extraction.add_argument("split", choices=SPLITS)
    for key in ("manifest", "encoder", "frozen", "output"):
        extraction.add_argument(key, type=Path)
    training = commands.add_parser("fit")
    for key in ("train", "calibration", "encoder", "output"):
        training.add_argument(key, type=Path)
    training.add_argument("--text", type=Path, required=True)
    training.add_argument("--tokenizer", type=Path, required=True)
    evaluation = commands.add_parser("evaluate")
    evaluation.add_argument("test", type=Path)
    evaluation.add_argument("output", type=Path)
    args = parser.parse_args()
    if args.pilot_classes:
        chosen = json.loads(args.pilot_classes.read_text())
        if not 10 <= len(chosen) <= 15 or len(chosen) != len(set(chosen)) or not set(chosen) <= VOCABULARY.keys():
            parser.error("Choose 10–15 distinct canonical IDs from the domain roster")
        CLASSES = tuple(chosen)
    if args.command == "historical-index":
        write(args.output, historical_index())
    elif args.command == "validate":
        frozen_data = json.loads(args.frozen.read_text())
        previous = []
        for split in SPLITS:
            rows, _, groups, hashes = verify(args.directory / f"{split}.json", frozen_data, split, bool(args.pilot_classes))
            current = dict(groups=groups, hashes=hashes)
            for other in previous:
                disjoint(current, other)
            previous.append(current)
            print(split, len(rows), "reviewed photos")
    else:
        {"extract": extract, "fit": fit, "evaluate": evaluate}[args.command](args)


if __name__ == "__main__":
    main()
