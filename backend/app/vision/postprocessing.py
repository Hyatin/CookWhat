"""Postprocessing — confidence thresholds, NMS, ambiguity detection."""

from __future__ import annotations

from dataclasses import dataclass

from backend.app.vision.schemas import (
    BBox,
    Detection,
    DetectionStatus,
    IngredientCandidate,
    RecognitionResult,
)


@dataclass
class ConfidencePolicy:
    """Configurable thresholds for detection status assignment."""
    high_threshold: float = 0.70   # >= this → CONFIDENT
    low_threshold: float = 0.35    # >= this → REVIEW, below → UNKNOWN
    ambiguity_gap: float = 0.10    # top1 - top2 < this → AMBIGUOUS


DEFAULT_POLICY = ConfidencePolicy()


def assign_status(
    candidates: list[IngredientCandidate],
    policy: ConfidencePolicy = DEFAULT_POLICY,
) -> DetectionStatus:
    """Assign a DetectionStatus based on candidate confidences and policy."""
    if not candidates:
        return DetectionStatus.UNKNOWN

    # Sort by confidence descending
    sorted_cands = sorted(candidates, key=lambda c: c.confidence, reverse=True)
    top = sorted_cands[0]

    if top.confidence < policy.low_threshold:
        return DetectionStatus.UNKNOWN

    # Check ambiguity: top two candidates close together
    if len(sorted_cands) >= 2:
        gap = sorted_cands[0].confidence - sorted_cands[1].confidence
        if gap < policy.ambiguity_gap:
            return DetectionStatus.AMBIGUOUS

    if top.confidence >= policy.high_threshold:
        return DetectionStatus.CONFIDENT

    return DetectionStatus.REVIEW


def compute_iou(box1: BBox, box2: BBox) -> float:
    """Compute Intersection over Union for two bounding boxes."""
    x1 = max(box1.x1, box2.x1)
    y1 = max(box1.y1, box2.y1)
    x2 = min(box1.x2, box2.x2)
    y2 = min(box1.y2, box2.y2)

    if x2 <= x1 or y2 <= y1:
        return 0.0

    inter = (x2 - x1) * (y2 - y1)
    area1 = (box1.x2 - box1.x1) * (box1.y2 - box1.y1)
    area2 = (box2.x2 - box2.x1) * (box2.y2 - box2.y1)
    union = area1 + area2 - inter

    return inter / union if union > 0 else 0.0


def apply_nms(
    detections: list[Detection],
    iou_threshold: float = 0.5,
) -> list[Detection]:
    """Apply Non-Maximum Suppression to remove duplicate detections.

    Keeps higher-confidence detection when two boxes overlap significantly
    and map to the same ingredient.
    """
    if not detections:
        return []

    # Sort by top candidate confidence descending
    def _max_conf(det: Detection) -> float:
        top = det.top_candidate
        return top.confidence if top else 0.0

    sorted_dets = sorted(detections, key=_max_conf, reverse=True)
    kept: list[Detection] = []

    for det in sorted_dets:
        top = det.top_candidate
        if top is None:
            continue

        is_dup = False
        for kept_det in kept:
            kept_top = kept_det.top_candidate
            if kept_top is None:
                continue
            if top.ingredient_id == kept_top.ingredient_id:
                iou = compute_iou(det.bbox, kept_det.bbox)
                if iou >= iou_threshold:
                    is_dup = True
                    break

        if not is_dup:
            kept.append(det)

    return kept
