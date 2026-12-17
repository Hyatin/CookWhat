"""VisionRecognizer protocol — the stable interface for all vision providers."""

from __future__ import annotations

from pathlib import Path
from typing import Protocol

from backend.app.vision.schemas import RecognitionResult


class VisionRecognizer(Protocol):
    """Protocol for vision ingredient recognition providers.

    Implementations must be stateless with respect to individual calls
    (model state is fine, but no per-request side effects).
    """

    @property
    def model_id(self) -> str:
        """Unique identifier for this model/provider."""
        ...

    def recognize(self, image_path: Path) -> RecognitionResult:
        """Run ingredient recognition on an image file.

        Args:
            image_path: Path to a local image file (jpg, png, webp).

        Returns:
            RecognitionResult with detections, confidence, and metadata.

        Raises:
            FileNotFoundError: If image_path does not exist.
            ValueError: If the image format is unsupported or corrupt.
        """
        ...
