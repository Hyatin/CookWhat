"""Load a pinned presence artifact once per worker."""
import hashlib
import json
import math
import os
from pathlib import Path

import numpy as np

from .providers.presence_head import PresenceHead
from .providers.presence_policy import PresencePolicy, normalized_scorer
from .providers.siglip2 import SiglipVision


def load_provider():
    manifest = Path(os.environ["COOKWHAT_VISION_MANIFEST"])
    config = json.loads(manifest.read_text())
    def verified(name, settings=config):
        path = manifest.parent / settings[name]
        with path.open("rb") as file:
            if hashlib.file_digest(file, "sha256").hexdigest() != settings[f"{name}_sha256"]:
                raise ValueError(f"Vision {name} hash mismatch")
        return path

    weights = verified("weights")
    classes = config["classes"]
    threads = int(os.getenv("COOKWHAT_VISION_THREADS", "2"))
    if not classes or len(set(classes)) != len(classes):
        raise ValueError("Invalid vision class configuration")
    if config.get("format") == "presence-policy-v1":
        vectors = np.load(verified("vectors"), allow_pickle=False)
        linear = PresenceHead(verified("linear"), len(classes))
        mlp = PresenceHead(verified("mlp"), len(classes))
        offsets, spreads = (np.asarray(config[key]) for key in ("offsets", "spreads"))
        if (vectors.shape != (len(classes), 768) or vectors.dtype != np.float32
                or not np.isfinite(vectors).all()
                or any(values.shape != (3, len(classes)) or not np.isfinite(values).all()
                       for values in (offsets, spreads)) or (spreads <= 0).any()):
            raise ValueError("Invalid calibrated scoring configuration")
        reject_vectors = None
        margin = config.get("rejection_margin", 0)
        if "rejection_vectors" in config:
            reject_vectors = np.load(verified("rejection_vectors"), allow_pickle=False)
            if (reject_vectors.ndim != 2 or reject_vectors.shape[1] != 768 or not reject_vectors.shape[0]
                    or not np.isfinite(reject_vectors).all() or not math.isfinite(margin)):
                raise ValueError("Invalid distractor configuration")
        heads = (lambda feature: feature @ vectors.T, linear.scores, mlp.scores)
        combine = normalized_scorer(heads, config["mode"], (offsets, spreads), reject_vectors, margin)
        regional = None
        if "regional_rejection_margin" in config:
            regional_margin = config["regional_rejection_margin"]
            if reject_vectors is None or not math.isfinite(regional_margin) or regional_margin < margin:
                raise ValueError("Invalid regional distractor margin")
            regional = normalized_scorer(heads, config["mode"], (offsets, spreads), reject_vectors, regional_margin)
        bank_settings = ([config] if "prototype_extension" in config else []) + config.get("prototype_extensions", [])
        claimed = set(classes)
        banks = []
        for settings in bank_settings:
            path = verified("prototype_extension", settings)
            banks.append(prototype_scorer(path, settings, claimed))
            claimed.update(settings["prototype_enabled"])
        experimental = []
        for settings in config.get("experimental_extensions", []):
            path = verified("prototype_extension", settings)
            experimental.append(prototype_scorer(path, settings, claimed, reject_vectors=reject_vectors))
            claimed.update(settings["prototype_enabled"])
        return PresencePolicy(SiglipVision(weights, threads=threads), combine, classes, config,
                              regional_scorer=regional, extension=combine_prototypes(banks),
                              experimental_extension=combine_prototypes(experimental))

    artifact = "head" if config.get("format") == "supervised-v1" else "vectors"
    path = verified(artifact)
    if set(classes) != config["thresholds"].keys():
        raise ValueError("Invalid vision class configuration")
    if artifact == "head":
        head = PresenceHead(path, len(classes))
        thresholds = [config["thresholds"][key] for key in classes]
        if any(value is not None and not math.isfinite(value) for value in thresholds):
            raise ValueError("Invalid vision thresholds")
        model = SiglipVision(weights, threads=threads)

        def recognize_supervised(image):
            scores = head.scores(model.embedding(image))
            return [key for key, score, threshold in zip(classes, scores, thresholds)
                    if threshold is not None and score >= threshold]

        return recognize_supervised

    features = np.load(path, allow_pickle=False)
    if (features.ndim != 3 or features.shape[0] != len(classes) or features.shape[2] != 768
            or features.shape[1] == 0 or not np.isfinite(features).all()
            or any(not math.isfinite(value) or not -1 <= value <= 1
                   for value in config["thresholds"].values())):
        raise ValueError("Invalid vision class configuration")
    model = SiglipVision(weights, features.reshape(-1, 768).astype(np.float32), threads)

    def recognize(image):
        scores = model.scores(image).reshape(len(classes), -1).max(axis=1)
        return [key for key, score in zip(classes, scores)
                if score >= config["thresholds"][key]]

    return recognize


def prototype_scorer(path, config, baseline, *, reject_vectors=None):
    labels = config["prototype_classes"]
    enabled = set(config["prototype_enabled"])
    with np.load(path, allow_pickle=False) as artifact:
        vectors, floors = artifact["vectors"], artifact["floors"]
    mode = config.get("prototype_mode", "winner")
    if (not labels or (mode == "winner" and len(labels) < 2) or len(set(labels)) != len(labels)
            or not enabled or not enabled <= set(labels) or enabled.intersection(baseline)
            or vectors.shape != (len(labels), 768) or floors.shape != (len(labels),)
            or not np.isfinite(vectors).all() or not np.isfinite(floors).all()):
        raise ValueError("Invalid prototype extension")

    if mode == "ranked":
        if enabled != set(labels) or reject_vectors is None:
            raise ValueError("Ranked Beta requires complete fitted coverage and distractors")
        rejection_margin = config["prototype_distractor_margin"]
        minimum_similarity = config["prototype_minimum_similarity"]
        if not math.isfinite(rejection_margin) or not 0 <= minimum_similarity <= 1:
            raise ValueError("Invalid Beta distractor margin")

        def rank_all(embedding):
            scores = embedding @ vectors.T
            eligibility = max(minimum_similarity, float(scores.max()) - .025,
                              float(np.max(embedding @ reject_vectors.T)) + rejection_margin)
            margins = scores - floors
            return {labels[i]: float(scores[i] + .25 * min(margins[i], .05))
                    for i in np.flatnonzero((margins >= 0) & (scores >= eligibility))}

        rank_all.scored_classes = tuple(labels)
        return rank_all

    if mode == "multilabel":
        publish = np.array([label in enabled for label in labels])

        def score_many(embedding):
            values = embedding @ vectors.T
            matches = np.flatnonzero(publish & (values >= floors) & (values >= values.max() - .025))
            return tuple(labels[i] for i in matches)

        return score_many
    if mode != "winner":
        raise ValueError("Unknown additive prototype policy")

    def score(embedding):
        scores = embedding @ vectors.T
        first, second = np.argsort(scores)[-2:][::-1]
        label = labels[first]
        if label in enabled and scores[first] >= floors[first] and scores[first] - scores[second] >= .035:
            return label
        return None

    return score


def combine_prototypes(banks):
    if len(banks) <= 1:
        return banks[0] if banks else None

    def score(embedding):
        results = []
        for bank in banks:
            candidates = bank(embedding)
            if candidates:
                results.extend((candidates,) if isinstance(candidates, str) else candidates)
        return tuple(results)

    return score
