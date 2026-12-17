"""Measure additive full-photo behavior without re-encoding cached views."""
import argparse
from collections import Counter, OrderedDict
import hashlib
import json
from pathlib import Path
from time import monotonic

import numpy as np
from PIL import Image

from scripts.vision_siglip_bulk import open_cache
from scripts.vision_siglip_expansion import digest, write


def run(args, shared=None):
    import torch

    from backend.app.vision.jobs import prepare_photo
    from backend.app.vision.providers.presence_policy import regional_boxes
    from backend.app.vision.providers.siglip2 import session, unit_vectors

    if shared is None:
        if not torch.cuda.is_available():
            raise RuntimeError("CUDA unavailable")
        encoder_sha = digest(args.encoder)
        model = session(args.encoder, 2, ["CUDAExecutionProvider", "CPUExecutionProvider"])
        if model.get_providers()[0] != "CUDAExecutionProvider":
            raise RuntimeError("CUDA provider did not initialize")
    else:
        encoder_sha, model, _, _ = shared
    metadata = json.loads(args.fit.read_text())
    model_path = args.fit.parent / "bulk-heads.npz"
    if encoder_sha != metadata["encoder_sha256"] or digest(model_path) != metadata["model_sha256"]:
        raise ValueError("Frozen weights changed")
    with np.load(model_path, allow_pickle=False) as archive:
        vectors, floors = archive["vectors"], archive["floors"]

    manifest_sha = digest(args.manifest)
    results = dict(fit_sha256=digest(args.fit), manifest_sha256=manifest_sha, rows={})
    for checkpoint in (args.output, args.output.with_suffix(".tmp")):
        if not checkpoint.exists():
            continue
        try:
            previous = json.loads(checkpoint.read_text())
        except (json.JSONDecodeError, UnicodeDecodeError):
            checkpoint.replace(checkpoint.with_name(checkpoint.name + ".corrupt"))
            continue
        if (isinstance(previous, dict) and isinstance(previous.get("rows"), dict)
                and all(previous.get(k) == results[k] for k in ("fit_sha256", "manifest_sha256"))):
            results["rows"].update(previous["rows"])
    seed = getattr(args, "seed", None) or args.manifest.parent / "seed.json"
    if seed.exists():
        previous = json.loads(seed.read_text())
        if all(previous[k] == results[k] for k in ("fit_sha256", "manifest_sha256")):
            results["rows"] = previous["rows"] | results["rows"]
    classes = metadata["classes"]
    checkpoint_every = 50 if shared is not None else 10
    boxes = [(0, 0, 1, 1, 1), *regional_boxes("detail_grid_interleaved")]
    with open_cache(args.cache / f"{encoder_sha}-photo-exif-rgb-1024-lanczos-bicubic224-v1.sqlite") as cache:
        for record in json.loads(args.manifest.read_text()):
            if args.trial_label and not record["complete"] and not any(
                    label in record["positive"] or label in record["known_absent"] for label in args.trial_label):
                continue
            identifier = record["id"]
            if identifier in results["rows"]:
                continue
            start = monotonic()
            memory = shared[2] if shared is not None else None
            verified = shared[3] if shared is not None else set()
            pixel_hash = record["sha256"]
            encoder_seconds = 0
            if memory is not None and pixel_hash in memory:
                embeddings = memory[pixel_hash]
                memory.move_to_end(pixel_hash)
                missing = []
            else:
                path = args.manifest.parent / record["path"]
                if pixel_hash not in verified:
                    if digest(path) != pixel_hash:
                        raise ValueError(f"Evidence checksum changed: {path}")
                    verified.add(pixel_hash)
                keys = [hashlib.sha256(json.dumps([record["sha256"], box]).encode()).hexdigest() for box in boxes]
                cached = [cache.execute("SELECT vector FROM features WHERE key=?", (key,)).fetchone() for key in keys]
                missing = [i for i, row in enumerate(cached) if row is None]
                if missing and args.cached_only:
                    raise ValueError(f"No cached features for calibration evidence: {identifier}")
                if missing:
                    with prepare_photo(path.read_bytes()) as image:
                        width, height = image.size
                        arrays = []
                        for i in missing:
                            l, t, r, b, d = boxes[i]
                            with image.crop((l*width//d, t*height//d, r*width//d, b*height//d)) as crop:
                                arrays.append(np.asarray(crop.resize((224, 224), Image.Resampling.BICUBIC),
                                                         dtype=np.float32))
                    pixels = (np.stack(arrays) / 127.5 - 1).transpose(0, 3, 1, 2)
                    encode_started = monotonic()
                    features = unit_vectors(np.concatenate([
                        model.run(["pooler_output"], {"pixel_values": pixels[j:j+8]})[0]
                        for j in range(0, len(pixels), 8)]))
                    encoder_seconds = monotonic() - encode_started
                    with cache:
                        for i, feature in zip(missing, features, strict=True):
                            value = np.asarray(feature, dtype="<f4").tobytes()
                            cache.execute("INSERT OR IGNORE INTO features VALUES (?,?)", (keys[i], value))
                            cached[i] = (value,)
                embeddings = np.stack([np.frombuffer(row[0], dtype="<f4") for row in cached])
                if memory is not None:
                    memory[pixel_hash] = embeddings
                    if len(memory) > 4096:
                        memory.popitem(last=False)
            scores = embeddings @ vectors.T
            qualifying = (scores >= floors) & (scores >= scores.max(axis=1, keepdims=True) - .025)
            votes = qualifying.sum(axis=0)
            results["rows"][identifier] = dict(positive=record["positive"], known_absent=record["known_absent"],
                  complete=record["complete"], negative_scene=record["negative_scene"],
                  candidates=[classes[i] for i in np.flatnonzero(votes >= 1)],
                  corroborated=[classes[i] for i in np.flatnonzero(votes >= 2)],
                  cache_hits=len(boxes)-len(missing), computed=len(missing), seconds=round(monotonic()-start, 3),
                  encoder_seconds=round(encoder_seconds, 6))
            if args.trial_label:
                trial = {}
                for label in args.trial_label:
                    index = classes.index(label)
                    competitive = scores[:, index] >= scores.max(axis=1) - .025
                    margins = sorted((float(value - floors[index]) for value in scores[competitive, index]),
                                     reverse=True)
                    if len(margins) >= 2:
                        trial[label] = margins[:4]
                results["rows"][identifier]["trial_view_margins"] = trial
            if len(results["rows"]) % checkpoint_every == 0:
                write(args.output, results)
                print(f"evaluated {len(results['rows'])} independent photos", flush=True)

    summarize(results, classes)
    write(args.output, results)


def summarize(results, classes):
    def verify_labels(key, method):
        counts = Counter()
        for row in results["rows"].values():
            if key in row["positive"]:
                counts["positive"] += 1
                counts["hit"] += key in row[method]
                if row["complete"]:
                    counts["complete_positive"] += 1
                    counts["complete_hit"] += key in row[method]
            elif row["complete"] or key in row["known_absent"]:
                counts["verified_absent"] += 1
                counts["false_accept"] += key in row[method]
                if row["negative_scene"]:
                    counts["nonfood_false_accept"] += key in row[method]
            elif key in row[method]:
                counts["unknown_return"] += 1
        return dict(counts)

    results["by_method"] = {method: {k: verify_labels(k, method) for k in classes}
                            for method in ("candidates", "corroborated")}
    results["evaluation_cache_hits"] = sum(row["cache_hits"] for row in results["rows"].values())
    results["evaluation_computed"] = sum(row["computed"] for row in results["rows"].values())
    results["reused_assessment_rows"] = sum(row.get("reused_assessment", False) for row in results["rows"].values())
    results["encoder_wall_seconds"] = sum(row.get("encoder_seconds", 0) for row in results["rows"].values())


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for option in ("manifest", "fit", "encoder", "cache", "output", "batch"):
        parser.add_argument(f"--{option}", type=Path, required=option in {"encoder", "cache"})
    parser.add_argument("--cached-only", action="store_true")
    parser.add_argument("--trial-label", action="append", default=[])
    args = parser.parse_args()
    if args.batch:
        import torch
        from backend.app.vision.providers.siglip2 import session

        if not torch.cuda.is_available():
            raise RuntimeError("CUDA unavailable")
        shared = (digest(args.encoder), session(args.encoder, 2, ["CUDAExecutionProvider", "CPUExecutionProvider"]),
                  OrderedDict(), set())
        if shared[1].get_providers()[0] != "CUDAExecutionProvider":
            raise RuntimeError("CUDA provider did not initialize")
        entries = json.loads(args.batch.read_text())
        if isinstance(entries, list):
            entries = dict.fromkeys(entries, [])
        for bank, labels in entries.items():
            args.trial_label = labels
            folder = args.batch.parent / bank
            args.fit = folder / "fit.json"
            args.seed = folder / "seed.json"
            args.output = folder / "assessment.json"
            print(f"assessing {bank}", flush=True)
            run(args, shared)
    else:
        run(args)
