"""GroundingDINO vision provider — open-vocabulary object detection.

Uses IDEA-Research GroundingDINO (Swin-T) for ingredient detection.
Apache-2.0 licensed. Runs locally on CPU — no external API calls.
"""

from __future__ import annotations

import re
import time
from difflib import SequenceMatcher
from pathlib import Path

import numpy as np
import torch
from PIL import Image

from backend.app.vision.schemas import (
    BBox,
    Detection,
    DetectionStatus,
    IngredientCandidate,
    RecognitionResult,
)
from backend.app.vision.vocabulary import VisionVocabulary


class GroundingDinoRecognizer:
    """Vision recognizer using GroundingDINO (open-vocabulary detector).

    GroundingDINO takes a text caption with period-separated phrases
    and detects objects matching those phrases in the image.

    Runs locally on CPU — no external API calls, no token cost.
    """

    MODEL_ID = "groundingdino-swint-ogc"
    CHECKPOINT_FILENAME = "groundingdino_swint_ogc.pth"

    def __init__(
        self,
        vocabulary: VisionVocabulary,
        model_dir: Path,
        box_threshold: float = 0.25,
        text_threshold: float = 0.25,
        device: str = "cpu",
    ):
        self._vocabulary = vocabulary
        self._box_threshold = box_threshold
        self._text_threshold = text_threshold
        self._device = device

        # Lazy-load model
        self._model = None
        self._model_dir = model_dir

    def _ensure_model(self):
        """Lazy-load GroundingDINO model on first use."""
        if self._model is not None:
            return

        from groundingdino.util.inference import load_model

        # Find config file in installed package
        import groundingdino.config
        config_dir = Path(groundingdino.config.__file__).parent
        config_path = str(config_dir / "GroundingDINO_SwinT_OGC.py")
        checkpoint_path = str(self._model_dir / self.CHECKPOINT_FILENAME)

        self._model = load_model(config_path, checkpoint_path, device=self._device)

    @property
    def model_id(self) -> str:
        return self.MODEL_ID

    def recognize(self, image_path: Path) -> RecognitionResult:
        """Run ingredient recognition on an image file.

        Builds a single caption from vocabulary prompts and runs
        GroundingDINO inference once per image.
        """
        if not image_path.exists():
            raise FileNotFoundError(f"Image not found: {image_path}")

        self._ensure_model()

        # Build caption from vocabulary
        caption = self._build_caption()
        if not caption:
            return RecognitionResult(
                detections=[], inference_ms=0.0, model_id=self.model_id
            )

        # Load and preprocess image
        from groundingdino.util.inference import load_image, predict

        image_source, image_tensor = load_image(str(image_path))

        # Run inference
        start = time.perf_counter()
        boxes, logits, phrases = predict(
            model=self._model,
            image=image_tensor,
            caption=caption,
            box_threshold=self._box_threshold,
            text_threshold=self._text_threshold,
            device=self._device,
        )
        inference_ms = (time.perf_counter() - start) * 1000

        # Convert to RecognitionResult
        h, w = image_source.shape[:2]
        detections = self._postprocess(boxes, logits, phrases, w, h)

        return RecognitionResult(
            detections=detections,
            inference_ms=inference_ms,
            model_id=self.model_id,
        )

    def _build_caption(self) -> str:
        """Build GroundingDINO caption from vocabulary prompts.

        Uses one representative prompt per ingredient to keep caption compact.
        GroundingDINO format: "tomato. potato. egg." (period-separated).
        """
        all_prompts = self._vocabulary.get_all_prompts()
        phrases = []
        for ing_id, prompts in all_prompts.items():
            if prompts:
                # Use first prompt (usually the canonical name)
                phrases.append(prompts[0].lower().strip())
        return ". ".join(phrases) + "." if phrases else ""

    def _postprocess(
        self,
        boxes: torch.Tensor,
        logits: torch.Tensor,
        phrases: list[str],
        img_w: int,
        img_h: int,
    ) -> list[Detection]:
        """Convert GroundingDINO raw output to Detection objects."""
        detections: list[Detection] = []

        if boxes.numel() == 0:
            return detections

        # boxes are in cxcywh normalized format, convert to xyxy
        from torchvision.ops import box_convert

        boxes_xyxy = box_convert(boxes, in_fmt="cxcywh", out_fmt="xyxy")

        for i in range(len(boxes_xyxy)):
            box = boxes_xyxy[i].tolist()
            confidence = logits[i].item()
            phrase = phrases[i] if i < len(phrases) else ""

            # Map phrase to canonical ingredient ID
            ingredient_id = self._map_phrase_to_ingredient(phrase)
            if ingredient_id is None:
                continue

            # Normalize bbox to [0, 1]
            bbox = BBox(
                x1=max(0.0, box[0]),
                y1=max(0.0, box[1]),
                x2=min(1.0, box[2]),
                y2=min(1.0, box[3]),
            )

            if not bbox.is_valid():
                continue

            candidates = [
                IngredientCandidate(
                    ingredient_id=ingredient_id,
                    confidence=confidence,
                    source_label=phrase,
                )
            ]

            detections.append(
                Detection(bbox=bbox, candidates=candidates)
            )

        return detections

    def _map_phrase_to_ingredient(self, phrase: str) -> str | None:
        """Map a detected phrase to a canonical ingredient ID.

        Uses exact match first, then fuzzy matching against vocabulary prompts.
        """
        phrase_clean = phrase.lower().strip()
        if not phrase_clean:
            return None

        # Build reverse map: prompt → ingredient_id
        all_prompts = self._vocabulary.get_all_prompts()

        # Exact match
        for ing_id, prompts in all_prompts.items():
            for p in prompts:
                if p.lower().strip() == phrase_clean:
                    return ing_id

        # Fuzzy match (sequence matcher)
        best_id = None
        best_score = 0.0
        for ing_id, prompts in all_prompts.items():
            for p in prompts:
                score = SequenceMatcher(None, phrase_clean, p.lower().strip()).ratio()
                if score > best_score and score > 0.6:
                    best_score = score
                    best_id = ing_id

        return best_id
