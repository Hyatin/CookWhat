"""Fit provenance-weighted region prototypes without treating unknown labels as absent."""
import argparse
from collections import defaultdict
import hashlib
import json
from pathlib import Path

import numpy as np
from PIL import Image, ImageOps


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def write(path, data):
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n")
    temporary.replace(path)


def prepare(args):
    from scripts.build_vision300_beta_fixture import perceptual, safe_box

    baseline = json.loads(args.baseline.read_text())
    target_rows = json.loads(args.targets.read_text())["targets"]
    allowed = {r["ingredient_id"] for r in target_rows
               if r.get("evidence_requirement") != "ocr_or_gtin_corroboration_required"} - set(baseline["classes"])
    for previous in args.exclude_cohort:
        allowed.difference_update(json.loads(previous.read_text())["classes"])
    independent = [args.roster.parent / json.loads(line)["path"] for line in args.roster.read_text().splitlines()]
    independent.extend(args.exclude)
    frozen_hashes = {digest(path) for path in independent}
    frozen_phashes = [perceptual(path)[0] for path in independent]
    all_rows = json.loads(args.source.read_text())
    frozen_groups = {row["group"] for row in all_rows if row["split"] != "train"}
    pools = defaultdict(dict)
    default_weights = {"Gold": 1.0, "Silver": .5}
    eligible = sorted((dict(r, weight=r.get("weight", default_weights.get(r["grade"], .2)))
                       for r in all_rows if r["split"] == "train"),
                      key=lambda row: (-row["weight"], row["sha256"]))
    for row in eligible:
        if (row["group"] in frozen_groups or row["sha256"] in frozen_hashes
                or not row.get("license") or not row.get("source_url")):
            continue
        for box in sorted(row["boxes"], key=lambda b: -b["bbox"][2] * b["bbox"][3]):
            if safe_box(box, *row["size"], allowed):
                pools[box["ingredient_id"]].setdefault(row["group"], (row, box))

    args.output.mkdir(parents=True, exist_ok=True)
    pixels = args.output / "images"
    pixels.mkdir(exist_ok=True)
    hash_cache = {}
    sides = {"fit": set(), "development": set()}
    selected = []
    classes = []
    priority = sorted(target_rows, key=lambda row: (-row["active_recipe_uses"], row["ingredient_id"]))
    for target in priority:
        label = target["ingredient_id"]
        if len(pools[label]) < args.fit + args.dev:
            continue
        accepted = {"fit": [], "development": []}
        candidates = sorted(pools[label].values(), key=lambda item: (-item[0]["weight"], item[0]["sha256"]))
        for row, box in candidates:
            group_key = int(hashlib.sha256(row["group"].encode()).hexdigest()[:8], 16)
            side = "development" if group_key % 5 == 0 else "fit"
            other = "fit" if side == "development" else "development"
            if len(accepted[side]) >= (args.dev if side == "development" else args.fit):
                continue
            path = args.source.parent / row["path"]
            if path not in hash_cache:
                if digest(path) != row["sha256"]:
                    raise ValueError(f"Source digest mismatch: {path}")
                hash_cache[path] = perceptual(path)[0]
            phash = hash_cache[path]
            if any((phash ^ item).bit_count() <= 6 for item in frozen_phashes):
                continue
            if any((phash ^ item).bit_count() <= 6 for item in sides[other]):
                continue
            if any((phash ^ sample["phash"]).bit_count() <= 6 for sample in accepted[side]):
                continue
            accepted[side].append(dict(row, box=box, label=label, role=side, phash=phash,
                                       path=f"images/{path.name}", source_path=row["path"]))
        if len(accepted["fit"]) != args.fit or len(accepted["development"]) != args.dev:
            continue
        if any((a["phash"] ^ b["phash"]).bit_count() <= 6
               for a in accepted["fit"] for b in accepted["development"]):
            continue
        classes.append(label)
        for side, samples in accepted.items():
            for sample in samples:
                sides[side].add(sample["phash"])
                destination = args.output / sample["path"]
                if not destination.exists():
                    destination.hardlink_to(args.source.parent / sample["source_path"])
                selected.append(sample)
        if len(classes) == args.classes:
            break
    if not classes:
        raise ValueError("No class has evidence for both source-group splits")
    write(args.output / "cohort.json", dict(classes=classes, rows=selected,
          source_sha256=digest(args.source), baseline_sha256=digest(args.baseline),
          encoder_sha256=baseline["weights_sha256"], independent_sha256=sorted(frozen_hashes),
          limits={"classes": args.classes, "fit_per_class": args.fit, "development_per_class": args.dev}))


def train(args):
    if args.cuda:
        import torch
        if not torch.cuda.is_available():
            raise RuntimeError("CUDA unavailable")
    from backend.app.vision.providers.siglip2 import session, unit_vectors

    cohort = json.loads(args.cohort.read_text())
    if digest(args.encoder) != cohort["encoder_sha256"]:
        raise ValueError("Frozen encoder digest mismatch")
    providers = ["CUDAExecutionProvider", "CPUExecutionProvider"] if args.cuda else ["CPUExecutionProvider"]
    model = session(args.encoder, 2, providers)
    if args.cuda and model.get_providers()[0] != "CUDAExecutionProvider":
        raise RuntimeError("CUDA provider did not initialize")
    rows = cohort["rows"]
    parts = args.output / "features"
    parts.mkdir(parents=True, exist_ok=True)
    features = []
    for start in range(0, len(rows), 8):
        batch = rows[start:start + 8]
        key = hashlib.sha256(json.dumps(batch, sort_keys=True).encode()).hexdigest()
        cached = parts / f"{key}.npy"
        if not cached.exists():
            pixels = []
            for row in batch:
                path = args.cohort.parent / row["path"]
                if digest(path) != row["sha256"]:
                    raise ValueError(f"Image hash mismatch: {path}")
                x, y, w, h = row["box"]["bbox"]
                with Image.open(path) as raw:
                    image = ImageOps.exif_transpose(raw).convert("RGB")
                    if image.size != tuple(row["size"]):
                        raise ValueError(f"Image geometry changed: {path}")
                    with image.crop((x, y, x + w, y + h)) as crop:
                        pixels.append(np.asarray(crop.resize((224, 224), Image.Resampling.BICUBIC),
                                                 dtype=np.float32))
            inputs = (np.stack(pixels) / 127.5 - 1).transpose(0, 3, 1, 2)
            result = unit_vectors(model.run(["pooler_output"], {"pixel_values": inputs})[0])
            with cached.with_suffix(".tmp").open("wb") as stream:
                np.save(stream, result, allow_pickle=False)
            cached.with_suffix(".tmp").replace(cached)
        features.extend(np.load(cached, allow_pickle=False))
        if start % 64 == 0:
            print(f"encoded {min(start + 8, len(rows))}/{len(rows)}", flush=True)

    features = np.asarray(features)
    classes = cohort["classes"]
    y = np.array([classes.index(r["label"]) for r in rows])
    fit = np.array([r["role"] == "fit" for r in rows])
    weights = np.array([r["weight"] for r in rows])
    prototypes = unit_vectors(np.array([
        np.average(features[fit & (y == i)], weights=weights[fit & (y == i)], axis=0)
        for i in range(len(classes))], dtype=np.float32))
    scores = features[~fit] @ prototypes.T
    truth = y[~fit]
    floors = [float(np.quantile(scores[truth == i, i], .25)) for i in range(len(classes))]
    output = args.output / "prototypes.npz"
    with output.with_suffix(".tmp").open("wb") as stream:
        np.savez(stream, vectors=prototypes, floors=np.asarray(floors))
    output.with_suffix(".tmp").replace(output)
    write(args.output / "fit.json", dict(cohort_sha256=digest(args.cohort), encoder_sha256=cohort["encoder_sha256"],
          prototypes_sha256=digest(output), classes=classes, backend=model.get_providers()[0],
          samples=len(rows), weak_development_top1=float((scores.argmax(axis=1) == truth).mean()),
          independently_validated_classes=[], release_ready=False))


def evaluate(args):
    from backend.app.vision.jobs import prepare_photo
    from backend.app.vision.providers.presence_policy import recommendations, regions
    from backend.app.vision.runtime import load_provider
    from time import monotonic

    fit = json.loads(args.fit.read_text())
    model_path = args.fit.parent / "prototypes.npz"
    if digest(model_path) != fit["prototypes_sha256"]:
        raise ValueError("Prototype artifact digest mismatch")
    with np.load(model_path, allow_pickle=False) as artifact:
        vectors, floors = artifact["vectors"], artifact["floors"]
    baseline = load_provider()
    classes = fit["classes"]
    scenes = [(r["id"], args.roster.parent / r["path"], r["truth"]) for r in
              map(json.loads, args.roster.read_text().splitlines())]
    original_labels = (["bell_pepper", "potato", "lemon"], ["tomato", "bell_pepper", "mushroom"])
    scenes.extend((path.name, path, list(known)) for path, known in zip(args.originals, original_labels, strict=True))
    state = {"prototypes_sha256": fit["prototypes_sha256"], "scenes": {}}
    if args.output.exists():
        existing = json.loads(args.output.read_text())
        if existing["prototypes_sha256"] == state["prototypes_sha256"]:
            state["scenes"] = existing["scenes"]
    for identifier, path, labels in scenes:
        sha = digest(path)
        if state["scenes"].get(identifier, {}).get("sha256") == sha:
            continue
        start = monotonic()
        expanded = set()
        with prepare_photo(path.read_bytes()) as image:
            feature = baseline.encoder.embedding(image)
            old = baseline.scorers(feature)
            regional = np.full(len(baseline.classes), -np.inf)
            for crop in regions(image, baseline.strategy):
                with crop:
                    embedding = baseline.encoder.embedding(crop)
                regional = np.maximum(regional, baseline.regional_scorer(embedding))
                values = embedding @ vectors.T
                first, second = np.argsort(values)[-2:][::-1]
                if values[first] >= floors[first] and values[first] - values[second] >= .035:
                    expanded.add(classes[first])
        retained = {x["id"] for x in recommendations(old, baseline.high, baseline.review, baseline.classes)}
        retained.update(x["id"] for x in recommendations(regional, np.full(len(baseline.classes), np.inf),
                                                         baseline.regional_review, baseline.classes))
        state["scenes"][identifier] = dict(sha256=sha, truth=labels, baseline=sorted(retained),
                                            expansion=sorted(expanded), seconds=round(monotonic()-start, 3),
                                            truth_complete=identifier not in {p.name for p in args.originals})
        write(args.output, state)
        print(f"evaluated {identifier} in {state['scenes'][identifier]['seconds']}s", flush=True)

    complete = [r for r in state["scenes"].values() if r["truth_complete"]]
    by_class = {}
    for key in classes:
        by_class[key] = dict(
            positives=sum(key in r["truth"] for r in complete),
            hits=sum(key in r["truth"] and key in r["expansion"] for r in complete),
            extra=sum(key not in r["truth"] and key in r["expansion"] for r in complete))
    state.update(by_class=by_class, nonfood_scenes=sum(not r["truth"] for r in complete),
                 nonfood_false_accepts=sum(not r["truth"] and bool(r["expansion"]) for r in complete),
                 release_ready=False, evaluation_scope="private prototype screen; no public capability claims")
    write(args.output, state)


def validate_presence(args):
    import torch
    from backend.app.vision.jobs import prepare_photo
    from backend.app.vision.providers.presence_policy import regions
    from backend.app.vision.providers.siglip2 import encode_prompts, session, unit_vectors

    if not torch.cuda.is_available():
        raise RuntimeError("CUDA unavailable")
    provider = ["CUDAExecutionProvider", "CPUExecutionProvider"]
    vision = session(args.encoder, 2, provider)
    if vision.get_providers()[0] != "CUDAExecutionProvider":
        raise RuntimeError("CUDA provider did not initialize")
    fit = json.loads(args.fit.read_text())
    with np.load(args.fit.parent / "prototypes.npz", allow_pickle=False) as archive:
        prototypes, floors = archive["vectors"], archive["floors"]
    baseline = json.loads((args.baseline / "beta-review-policy.json").read_text())
    if digest(args.encoder) != fit["encoder_sha256"]:
        raise ValueError("Frozen encoder digest mismatch")
    labels = json.loads(args.labels.read_text())
    names = [labels[key] for key in fit["classes"]]
    text = session(args.text, 2, provider)
    prompts = [template.format(name) for name in names
               for template in ("a photo of {}", "a photo of {} as a cooking ingredient")]
    language = encode_prompts(text, args.tokenizer, prompts)
    language = unit_vectors(language.reshape(len(names), 2, -1).mean(axis=1))
    np.save(args.output.parent / "text-prototypes.npy", language, allow_pickle=False)
    incumbents = np.load(args.baseline / baseline["vectors"], allow_pickle=False)
    distractors = np.load(args.baseline / baseline["rejection_vectors"], allow_pickle=False)
    competitors = np.concatenate((incumbents, distractors))
    state = {"rows": {}, "prototypes_sha256": fit["prototypes_sha256"],
             "validation_manifest_sha256": digest(args.validation)}
    if args.output.exists():
        previous = json.loads(args.output.read_text())
        if all(previous[k] == state[k] for k in ("prototypes_sha256", "validation_manifest_sha256")):
            state["rows"] = previous["rows"]
    classes = fit["classes"]
    for row in json.loads(args.validation.read_text()):
        if row["status"] != "validation_only" or row["image_id"] in state["rows"]:
            continue
        path = args.validation.parent / row["path"]
        if digest(path) != row["sha256"]:
            raise ValueError(f"Validation image digest mismatch: {path}")
        crops = []
        with prepare_photo(path.read_bytes()) as image:
            for crop in [image, *regions(image, "detail_grid")]:
                with crop:
                    crops.append(np.asarray(crop.resize((224, 224), Image.Resampling.BICUBIC), dtype=np.float32))
        arrays = (np.stack(crops) / 127.5 - 1).transpose(0, 3, 1, 2)
        embeddings = unit_vectors(np.concatenate([
            vision.run(["pooler_output"], {"pixel_values": arrays[i:i+8]})[0]
            for i in range(0, len(arrays), 8)]))
        votes, consensus = set(), set()
        for feature in embeddings:
            scores = feature @ prototypes.T
            first, second = np.argsort(scores)[-2:][::-1]
            if scores[first] >= floors[first] and scores[first] - scores[second] >= .035:
                votes.add(classes[first])
                text_scores = feature @ language.T
                if text_scores.argmax() == first and text_scores[first] >= (feature @ competitors.T).max():
                    consensus.add(classes[first])
        state["rows"][row["image_id"]] = dict(positive=row["positive"], known_absent=row["known_absent"],
                                                prototype=sorted(votes), consensus=sorted(consensus))
        write(args.output, state)
        if len(state["rows"]) % 10 == 0:
            print(f"verified-label images evaluated: {len(state['rows'])}", flush=True)
    state["per_class"] = {}
    for key in classes:
        results = list(state["rows"].values())
        state["per_class"][key] = {
            "positive": sum(key in r["positive"] for r in results),
            "known_absent": sum(key in r["known_absent"] for r in results),
            **{method: dict(
                hits=sum(key in r[method] and key in r["positive"] for r in results),
                false_accepts=sum(key in r[method] and key in r["known_absent"] for r in results),
                unknown=sum(key in r[method] and key not in r["positive"] and key not in r["known_absent"] for r in results))
               for method in ("prototype", "consensus")},
        }
    state["scope"] = "partial-label independent evidence; unknown labels are not scored as negatives"
    write(args.output, state)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    prep = commands.add_parser("prepare")
    for option in ("source", "targets", "baseline", "roster", "output"):
        prep.add_argument(f"--{option}", type=Path, required=True)
    prep.add_argument("--exclude", type=Path, nargs="*", default=[])
    prep.add_argument("--exclude-cohort", type=Path, action="append", default=[])
    prep.add_argument("--classes", type=int, default=38)
    prep.add_argument("--fit", type=int, default=20)
    prep.add_argument("--dev", type=int, default=5)
    fit = commands.add_parser("train")
    for option in ("cohort", "encoder", "output"):
        fit.add_argument(f"--{option}", type=Path, required=True)
    fit.add_argument("--cuda", action="store_true")
    audit = commands.add_parser("evaluate")
    for option in ("fit", "roster", "output"):
        audit.add_argument(f"--{option}", type=Path, required=True)
    audit.add_argument("--originals", type=Path, nargs=2, required=True)
    validation = commands.add_parser("validate-presence")
    for option in ("fit", "validation", "encoder", "text", "tokenizer", "baseline", "labels", "output"):
        validation.add_argument(f"--{option}", type=Path, required=True)
    args = parser.parse_args()
    {"prepare": prepare, "train": train, "evaluate": evaluate,
     "validate-presence": validate_presence}[args.command](args)


if __name__ == "__main__":
    main()
