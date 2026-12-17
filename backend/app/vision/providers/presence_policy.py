"""Region and candidate policies for a single frozen embedding per view."""
from collections import Counter
from itertools import islice
from time import monotonic

import numpy as np


OFFSET_BOXES = tuple((left, top, left + 18, top + 24, 100)
                     for top, columns in ((5, (17, 56)), (29, (17, 56)),
                                          (36, (8, 65)), (53, (17, 56)))
                     for left in columns)


def regional_boxes(strategy):
    if strategy == "center":
        yield (1, 1, 7, 7, 8)
    if strategy == "quadrants":
        for top in (0, 3):
            for left in (0, 3):
                yield (left, top, left + 5, top + 5, 8)
    if strategy in {"grid", "detail_grid"}:
        for top in (0, 31, 62):
            for left in (0, 31, 62):
                yield (left, top, left + 38, top + 38, 100)
    if strategy in {"detail_grid", "detail"}:
        for row in range(5):
            for col in range(row % 2, 5, 2):
                left, top = col * 79, row * 79
                yield (left, top, left + 84, top + 84, 400)
    if strategy == "detail_grid_offset":
        # Fill the gaps between fine crops with overlapping portrait-shaped views.
        for index, box in enumerate(regional_boxes("detail_grid_interleaved")):
            yield box
            if index % 2 == 0 and index // 2 < len(OFFSET_BOXES):
                yield OFFSET_BOXES[index // 2]
    if strategy == "detail_grid_interleaved":
        detail = regional_boxes("detail")
        for index, box in enumerate(regional_boxes("grid")):
            yield box
            yield from islice(detail, 2 if index < 4 else 1)


def regions(image, strategy):
    for box in regional_boxes(strategy):
        yield crop_region(image, box, strategy)


def crop_region(image, box, strategy):
    width, height = image.size
    left, top, right, bottom, scale = box
    if strategy == "quadrants":
        # Preserve the endpoint rounding of the archived detector policy.
        return image.crop((left * width // scale, top * height // scale,
                           left * width // scale + 5 * width // scale,
                           top * height // scale + 5 * height // scale))
    return image.crop((left * width // scale, top * height // scale,
                       right * width // scale, bottom * height // scale))


def recommendations(scores, high, review, classes):
    return [{"id": key, "tier": "high" if value >= strict else "review"}
            for key, value, strict, soft in zip(classes, scores, high, review)
            if value >= soft]


class PresencePolicy:
    def __init__(self, encoder, scorers, classes, config, *, regional_scorer=None, extension=None, experimental_extension=None):
        self.encoder = encoder
        self.scorers = scorers
        self.regional_scorer = regional_scorer or scorers
        self.extension = extension
        self.experimental_extension = experimental_extension
        self.extension_min_votes = config.get("extension_min_votes", 1)
        self.extension_votes = config.get("extension_votes", {})
        self.experimental_votes = config.get("experimental_votes", {})
        self.experimental_priority = config.get("experimental_priority", {})
        self.candidate_alternatives = config.get("candidate_alternatives", {})
        self.classes = classes
        self.strategy = config["regions"]
        self.budget = config["budget_seconds"]
        self.high = np.asarray(config["high"], dtype=float)
        self.review = np.asarray(config["review"], dtype=float)
        self.regional_review = np.asarray(config.get("regional_review", config["review"]), dtype=float)
        self.reserved = config["region_seconds"]
        if (self.strategy not in {"none", "center", "quadrants", "grid", "detail_grid", "detail_grid_interleaved", "detail_grid_offset"}
                or not 0 < self.reserved < self.budget <= 18
                or any(c.shape != (len(classes),) or not np.isfinite(c).all()
                       for c in (self.high, self.review, self.regional_review))
                or (self.review > self.high).any()
                or not isinstance(self.extension_min_votes, int) or not 1 <= self.extension_min_votes <= 23
                or any(not isinstance(n, int) or not self.extension_min_votes <= n <= 23
                       for n in self.extension_votes.values())
                or any(not isinstance(n, int) or not 2 <= n <= 23
                       for n in self.experimental_votes.values())
                or any(not isinstance(n, int) or n < 0 for n in self.experimental_priority.values())):
            raise ValueError("Invalid candidate policy")

    def recognize_with_progress(self, image, phase, cancelled, *, experimental=False):
        start = monotonic()
        embedding = self.encoder.embedding(image)
        whole = self.scorers(embedding)
        result = recommendations(whole, self.high, self.review, self.classes)
        additional = Counter()
        exploratory = Counter()
        exploratory_confidence = {}

        def add_extension(features, *, standard=True):
            if standard and self.extension is not None:
                scored = self.extension(features)
                if scored:
                    additional.update((scored,) if isinstance(scored, str) else scored)

            if experimental and self.experimental_extension is not None:
                scored = self.experimental_extension(features)
                if scored:
                    if isinstance(scored, dict):
                        exploratory.update(scored.keys())
                        for key, margin in scored.items():
                            exploratory_confidence[key] = max(exploratory_confidence.get(key, 0), margin)
                    else:
                        exploratory.update((scored,) if isinstance(scored, str) else scored)

        add_extension(embedding)

        def finish(standard):
            standard = standard + self.extension_candidates(additional)
            standard_ids = {row["id"] for row in standard}
            def rank_experimental(key):
                votes = exploratory[key]
                if exploratory_confidence:
                    required = self.experimental_votes.get(key, 2)
                    return (-exploratory_confidence.get(key, 0), -(votes / required), -votes, key)
                if not self.experimental_priority:
                    return (-votes, key)
                required = self.experimental_votes.get(key, 2)
                return (-(votes / required), -votes, self.experimental_priority.get(key, len(self.experimental_priority)), key)

            extras = sorted((key for key, votes in exploratory.items()
                             if votes >= self.experimental_votes.get(key, 2) and key not in standard_ids),
                            key=rank_experimental)
            shown = extras[:4]
            visible = standard_ids | set(shown)
            candidates = []
            for key in shown:
                item = {"id": key, "tier": "experimental"}
                related = sorted(visible.intersection(self.candidate_alternatives.get(key, ())) - {key})
                if related:
                    item["alternatives"] = related
                candidates.append(item)
            return standard + candidates
        if (self.strategy == "none" or min(image.size) < 112 or cancelled()
                or (result and self.strategy not in {"grid", "detail_grid", "detail_grid_interleaved", "detail_grid_offset"})
                or (len(result) == len(self.classes) and self.extension is None
                    and not (experimental and self.experimental_extension))):
            return finish(result)
        phase("regional")
        regional = None
        for box in regional_boxes(self.strategy):
            if cancelled() or monotonic() - start > self.budget - self.reserved:
                break
            with crop_region(image, box, self.strategy) as crop:
                embedding = self.encoder.embedding(crop)
                values = self.regional_scorer(embedding)
                # The supplemental crops are outside the calibration geometry
                # of the standard additive banks.
                supplemental = self.strategy == "detail_grid_offset" and box in OFFSET_BOXES
                add_extension(embedding, standard=not supplemental)
                regional = values if regional is None else np.maximum(regional, values)
        if regional is None:
            return finish(result)
        whole_ids = {item["id"] for item in result}
        regional_items = recommendations(regional, np.full(len(self.classes), np.inf), self.regional_review, self.classes)
        return finish(result + [item for item in regional_items if item["id"] not in whole_ids])

    def extension_candidates(self, votes):
        return [{"id": key, "tier": "review"} for key, count in sorted(votes.items())
                if count >= self.extension_votes.get(key, self.extension_min_votes)]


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
