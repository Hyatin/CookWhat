"""Vision result schemas — stable data structures for recognition output."""

from dataclasses import dataclass, field
from enum import Enum


class DetectionStatus(str, Enum):
    CONFIDENT = "CONFIDENT"
    REVIEW = "REVIEW"
    AMBIGUOUS = "AMBIGUOUS"
    UNKNOWN = "UNKNOWN"


@dataclass
class BBox:
    """Bounding box in normalized coordinates [0, 1]."""
    x1: float  # left
    y1: float  # top
    x2: float  # right
    y2: float  # bottom

    def is_valid(self) -> bool:
        return (
            0.0 <= self.x1 <= 1.0
            and 0.0 <= self.y1 <= 1.0
            and 0.0 <= self.x2 <= 1.0
            and 0.0 <= self.y2 <= 1.0
            and self.x1 < self.x2
            and self.y1 < self.y2
        )


@dataclass
class IngredientCandidate:
    """A single candidate ingredient from detection."""
    ingredient_id: str
    confidence: float
    source_label: str | None = None  # original model label before mapping


@dataclass
class Detection:
    """A single detection in the image."""
    bbox: BBox
    candidates: list[IngredientCandidate] = field(default_factory=list)
    status: DetectionStatus = DetectionStatus.UNKNOWN

    @property
    def top_candidate(self) -> IngredientCandidate | None:
        return self.candidates[0] if self.candidates else None


@dataclass
class RecognitionResult:
    """Complete result of ingredient recognition for one image."""
    detections: list[Detection] = field(default_factory=list)
    inference_ms: float = 0.0
    model_id: str = ""
    warnings: list[str] = field(default_factory=list)

    @property
    def unique_ingredient_ids(self) -> list[str]:
        """Deduplicated set of ingredient IDs from CONFIDENT/REVIEW detections."""
        seen: set[str] = set()
        result: list[str] = []
        for det in self.detections:
            if det.status in (DetectionStatus.CONFIDENT, DetectionStatus.REVIEW):
                top = det.top_candidate
                if top and top.ingredient_id not in seen:
                    seen.add(top.ingredient_id)
                    result.append(top.ingredient_id)
        return result

    @property
    def confident_ids(self) -> list[str]:
        """Ingredient IDs with CONFIDENT status."""
        seen: set[str] = set()
        result: list[str] = []
        for det in self.detections:
            if det.status == DetectionStatus.CONFIDENT:
                top = det.top_candidate
                if top and top.ingredient_id not in seen:
                    seen.add(top.ingredient_id)
                    result.append(top.ingredient_id)
        return result
