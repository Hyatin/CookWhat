"""Region and candidate policies for a single frozen embedding per view."""
from time import monotonic

import numpy as np


def regions(image, strategy):
    width, height = image.size
    if strategy == "center":
        yield image.crop((width // 8, height // 8, width - width // 8, height - height // 8))
    if strategy == "quadrants":
        for top in (0, height * 3 // 8):
            for left in (0, width * 3 // 8):
                yield image.crop((left, top, left + width * 5 // 8, top + height * 5 // 8))


def recommendations(scores, high, review, classes):
    return [{"id": key, "tier": "high" if value >= strict else "review"}
            for key, value, strict, soft in zip(classes, scores, high, review)
            if value >= soft]


class PresencePolicy:
    def __init__(self, encoder, scorers, classes, config):
        self.encoder = encoder
        self.scorers = scorers
        self.classes = classes
        self.strategy = config["regions"]
        self.budget = config["budget_seconds"]
        self.high = np.asarray(config["high"], dtype=float)
        self.review = np.asarray(config["review"], dtype=float)
        self.regional_review = np.asarray(config.get("regional_review", config["review"]), dtype=float)
        self.reserved = config["region_seconds"]
        if (self.strategy not in {"none", "center", "quadrants"} or not 0 < self.reserved < self.budget <= 5
                or any(c.shape != (len(classes),) or not np.isfinite(c).all()
                       for c in (self.high, self.review, self.regional_review))
                or (self.review > self.high).any()):
            raise ValueError("Invalid candidate policy")

    def recognize_with_progress(self, image, phase, cancelled):
        start = monotonic()
        whole = self.scorers(self.encoder.embedding(image))
        result = recommendations(whole, self.high, self.review, self.classes)
        if result or self.strategy == "none" or min(image.size) < 112 or cancelled():
            return result
        phase("regional")
        regional = None
        for crop in regions(image, self.strategy):
            with crop:
                if cancelled() or monotonic() - start > self.budget - self.reserved:
                    break
                values = self.scorers(self.encoder.embedding(crop))
                regional = values if regional is None else np.maximum(regional, values)
        if regional is None:
            return []
        return recommendations(regional, np.full(len(self.classes), np.inf), self.regional_review, self.classes)


def normalized_scorer(heads, mode, scales, rejection_vectors=None, rejection_margin=0):
    offsets, spreads = scales

    def score(feature):
        raw = np.stack([head(feature) for head in heads])
        measured = (raw - offsets) / spreads
        if mode == "relative":
            winners = raw.argmax(axis=1)
            runner_up = np.partition(raw, -2, axis=1)[:, -2]
            alternatives = np.broadcast_to(raw.max(axis=1)[:, None], raw.shape).copy()
            alternatives[np.arange(len(heads)), winners] = runner_up
            margins = (raw - alternatives) / np.array([[.03], [.4], [1.2]])
            result = np.minimum(2 * np.median(margins, axis=0), np.median(measured, axis=0) + 1.6)
        elif mode == "fusion":
            # Consensus requires agreement by the zero-shot head and at least one fitted head.
            result = np.minimum(measured[0], np.maximum(measured[1], measured[2]))
        elif mode == "union":
            result = np.maximum.reduce(measured)
        else:
            result = measured[{"zero": 0, "linear": 1, "mlp": 2}[mode]]
        if rejection_vectors is not None:
            distractor = np.max(feature @ rejection_vectors.T)
            result = np.where(raw[0] - distractor >= rejection_margin, result, -np.inf)
        return result

    return score
