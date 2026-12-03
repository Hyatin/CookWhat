"""Mock vision recognizer for testing — no real model required."""

from __future__ import annotations

from pathlib import Path

from backend.app.vision.schemas import (
    BBox,
    Detection,
    DetectionStatus,
    IngredientCandidate,
    RecognitionResult,
)


class MockVisionRecognizer:
    """Fake recognizer that returns configurable results for testing."""

    def __init__(self, preset_results: dict[str, RecognitionResult] | None = None):
        """Initialize with optional preset results keyed by filename.

        Args:
            preset_results: Map from filename (or stem) to RecognitionResult.
        """
        self._presets = preset_results or {}
        self._call_log: list[Path] = []

    @property
    def model_id(self) -> str:
        return "mock"

    @property
    def call_log(self) -> list[Path]:
        return list(self._call_log)

    def recognize(self, image_path: Path) -> RecognitionResult:
        self._call_log.append(image_path)

        # Check presets by filename or stem
        name = image_path.name
        stem = image_path.stem
        for key in (name, stem):
            if key in self._presets:
                return self._presets[key]

        # Default: return empty result
        return RecognitionResult(
            detections=[],
            inference_ms=1.0,
            model_id="mock",
        )

    def add_preset(self, key: str, result: RecognitionResult) -> None:
        """Add a preset result for a given filename/stem."""
        self._presets[key] = result


def make_mock_detection(
    ingredient_id: str,
    confidence: float,
    bbox: tuple[float, float, float, float] = (0.1, 0.1, 0.5, 0.5),
    source_label: str | None = None,
    candidates: list[IngredientCandidate] | None = None,
) -> Detection:
    """Helper to create a Detection for testing."""
    if candidates is None:
        candidates = [
            IngredientCandidate(
                ingredient_id=ingredient_id,
                confidence=confidence,
                source_label=source_label or ingredient_id,
            )
        ]
    return Detection(
        bbox=BBox(*bbox),
        candidates=candidates,
        status=DetectionStatus.CONFIDENT if confidence >= 0.7 else DetectionStatus.REVIEW,
    )


def make_mock_result(
    ingredient_ids: list[str],
    confidences: list[float] | None = None,
    model_id: str = "mock",
) -> RecognitionResult:
    """Helper to create a RecognitionResult for testing."""
    if confidences is None:
        confidences = [0.85] * len(ingredient_ids)

    detections = []
    for i, (ing_id, conf) in enumerate(zip(ingredient_ids, confidences)):
        x_offset = (i % 3) * 0.3
        y_offset = (i // 3) * 0.3
        detections.append(make_mock_detection(
            ingredient_id=ing_id,
            confidence=conf,
            bbox=(0.05 + x_offset, 0.05 + y_offset, 0.25 + x_offset, 0.25 + y_offset),
        ))

    return RecognitionResult(
        detections=detections,
        inference_ms=5.0,
        model_id=model_id,
    )
