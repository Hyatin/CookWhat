"""Vision service — orchestrates recognition pipeline."""

from __future__ import annotations

import time
from pathlib import Path

from backend.app.vision.postprocessing import (
    ConfidencePolicy,
    DEFAULT_POLICY,
    apply_nms,
    assign_status,
)
from backend.app.vision.preprocessing import load_and_preprocess
from backend.app.vision.schemas import Detection, RecognitionResult
from backend.app.vision.vocabulary import VisionVocabulary


class VisionService:
    """High-level service for ingredient recognition.

    Orchestrates: preprocess → detect → postprocess → map to canonical IDs.
    Uses a VisionRecognizer provider under the hood.
    """

    def __init__(
        self,
        recognizer,  # VisionRecognizer protocol
        vocabulary: VisionVocabulary,
        policy: ConfidencePolicy = DEFAULT_POLICY,
    ):
        self._recognizer = recognizer
        self._vocabulary = vocabulary
        self._policy = policy

    @property
    def model_id(self) -> str:
        return self._recognizer.model_id

    def recognize(self, image_path: Path) -> RecognitionResult:
        """Run the full recognition pipeline on an image.

        Args:
            image_path: Path to a local image file.

        Returns:
            RecognitionResult with canonical ingredient IDs, confidence, and metadata.
        """
        # Preprocess (validate + load)
        start = time.perf_counter()
        _ = load_and_preprocess(image_path)  # validate; provider handles its own load
        preprocess_ms = (time.perf_counter() - start) * 1000

        # Run provider recognition
        result = self._recognizer.recognize(image_path)

        # Postprocess: assign status for each detection
        for det in result.detections:
            det.status = assign_status(det.candidates, self._policy)

        # NMS to remove duplicate boxes for same ingredient
        result.detections = apply_nms(result.detections)

        # Update timing
        result.inference_ms += preprocess_ms

        return result

    def recognize_and_accept(
        self, image_path: Path
    ) -> tuple[list[str], RecognitionResult]:
        """Recognize and return auto-accepted ingredient IDs + full result.

        Only CONFIDENT detections are auto-accepted.
        REVIEW/AMBIGUOUS detections require user confirmation.

        Returns:
            (accepted_ingredient_ids, full_result)
        """
        result = self.recognize(image_path)
        accepted = result.confident_ids
        return accepted, result
