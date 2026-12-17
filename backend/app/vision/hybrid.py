"""Combine review-only detector, crop classifier and packaging evidence."""
from collections import defaultdict
from dataclasses import dataclass
import math
import re
import unicodedata

from .schemas import BBox, Detection, DetectionStatus, IngredientCandidate


@dataclass(frozen=True)
class Evidence:
    ingredient_id: str
    source: str
    score: float
    bbox: BBox


def overlaps(a, b):
    area = max(0, min(a.x2, b.x2) - max(a.x1, b.x1)) * max(0, min(a.y2, b.y2) - max(a.y1, b.y1))
    union = (a.x2 - a.x1) * (a.y2 - a.y1) + (b.x2 - b.x1) * (b.y2 - b.y1) - area
    return area / union


def fuse(evidence, modes, overlap_threshold=0.55):
    """Treat correlated visual signals conservatively; leave final confirmation to the user."""
    groups = []
    for item in sorted(evidence, key=lambda x: -x.score):
        if not item.bbox.is_valid() or not math.isfinite(item.score) or not 0 <= item.score <= 1:
            continue
        group = next((group for bbox, group in groups if overlaps(bbox, item.bbox) >= overlap_threshold), None)
        if group is None:
            group = []
            groups.append((item.bbox, group))
        group.append(item)
    detections = []
    for bbox, items in groups:
        by_food = defaultdict(dict)
        for item in items:
            mode = modes.get(item.ingredient_id)
            if mode is None or (mode == "text" and item.source not in {"barcode", "ocr"}):
                continue
            values = by_food[item.ingredient_id]
            values[item.source] = max(values.get(item.source, 0), item.score)
        ranked = sorted(by_food.items(), key=lambda row: (
            "barcode" not in row[1], "ocr" not in row[1], -max(row[1].values()), row[0],
        ))
        candidates = [IngredientCandidate(i, max(scores.values()), "+".join(sorted(scores)))
                      for i, scores in ranked[:3]]
        if not candidates:
            status = DetectionStatus.UNKNOWN
        elif len(candidates) > 1:
            status = DetectionStatus.AMBIGUOUS
        else:
            status = DetectionStatus.REVIEW
        detections.append(Detection(bbox, candidates, status))
    return detections


def gtin(value):
    """Return a canonical GTIN-14 only if the decoded identifier validates."""
    if len(value) not in {8, 12, 13, 14} or not value.isascii() or not value.isdigit():
        return None
    weighted = sum(int(digit) * (3 if index % 2 == 0 else 1)
                   for index, digit in enumerate(reversed(value[:-1])))
    return value.zfill(14) if (weighted + int(value[-1])) % 10 == 0 else None


def normalize_packaging_text(text):
    return " ".join(re.findall(r"[^\W_]+", unicodedata.normalize("NFKC", text).casefold()))


def packaging_candidates(text, aliases):
    """Exact approved name matches only. Multiple matched identities stay ambiguous."""
    words = " " + normalize_packaging_text(text) + " "
    return sorted({ingredient for alias, ingredient in aliases.items()
                   if (term := normalize_packaging_text(alias)) and f" {term} " in words})
