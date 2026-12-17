"""OWL-ViT vision provider — local open-vocabulary ingredient detection."""

from __future__ import annotations

import time
from pathlib import Path

import torch
from PIL import Image
from transformers import OwlViTForObjectDetection, OwlViTProcessor

from backend.app.vision.schemas import (
    BBox,
    Detection,
    DetectionStatus,
    IngredientCandidate,
    RecognitionResult,
)
from backend.app.vision.vocabulary import VisionVocabulary


class OwlViTRecognizer:
    """Vision recognizer using Google's OWL-ViT (open-vocabulary CLIP-based detector).

    Runs locally on CPU — no external API calls, no token cost.
    """

    MODEL_ID = "owlvit-base-patch32"
    HF_REPO = "google/owlvit-base-patch32"
    # Pinned revision for reproducibility
    HF_REVISION = "cbc355fb364588351c5d51c7f74465e8e7ec6f72"

    def __init__(
        self,
        vocabulary: VisionVocabulary,
        model_cache_dir: Path | None = None,
        box_threshold: float = 0.15,
        text_threshold: float = 0.10,
    ):
        self._vocabulary = vocabulary
        self._box_threshold = box_threshold
        self._text_threshold = text_threshold

        # Load model with pinned revision
        cache_dir = str(model_cache_dir) if model_cache_dir else None
        self._processor = OwlViTProcessor.from_pretrained(
            self.HF_REPO, revision=self.HF_REVISION, cache_dir=cache_dir, local_files_only=True
        )
        self._model = OwlViTForObjectDetection.from_pretrained(
            self.HF_REPO, revision=self.HF_REVISION, cache_dir=cache_dir, local_files_only=True
        )
        self._model.eval()

    @property
    def model_id(self) -> str:
        return self.MODEL_ID

    def recognize(self, image_path: Path) -> RecognitionResult:
        """Run ingredient recognition on an image file.

        Uses the vision vocabulary prompts to query OWL-ViT for each
        visual ingredient category.
        """
        if not image_path.exists():
            raise FileNotFoundError(f"Image not found: {image_path}")

        img = Image.open(image_path).convert("RGB")

        # Build text prompts from vocabulary
        all_prompts = self._vocabulary.get_all_prompts()
        if not all_prompts:
            return RecognitionResult(
                detections=[], inference_ms=0.0, model_id=self.model_id
            )

        # Group prompts into batches for OWL-ViT
        # OWL-ViT takes a list of text queries per image
        # We batch by ingredient to map results back
        prompt_to_id: dict[str, str] = {}
        text_queries: list[str] = []
        for ing_id, prompts in all_prompts.items():
            for p in prompts:
                prompt_to_id[p.lower()] = ing_id
                text_queries.append(p)

        # Run inference in batches (OWL-ViT handles multiple text queries)
        start = time.perf_counter()
        detections = self._run_detection(img, text_queries, prompt_to_id)
        inference_ms = (time.perf_counter() - start) * 1000

        return RecognitionResult(
            detections=detections,
            inference_ms=inference_ms,
            model_id=self.model_id,
        )

    def _run_detection(
        self,
        img: Image.Image,
        text_queries: list[str],
        prompt_to_id: dict[str, str],
    ) -> list[Detection]:
        """Run OWL-ViT detection with the given text queries."""
        detections: list[Detection] = []

        # OWL-ViT processes one set of text queries at a time
        # We process in a single batch
        inputs = self._processor(
            text=[text_queries], images=img, return_tensors="pt"
        )

        with torch.no_grad():
            outputs = self._model(**inputs)

        # Post-process
        target_sizes = torch.tensor([img.size[::-1]])  # (h, w)
        results = self._processor.post_process_object_detection(
            outputs, threshold=self._box_threshold, target_sizes=target_sizes
        )[0]

        boxes = results["boxes"]
        scores = results["scores"]
        labels = results["labels"]

        for box, score, label_idx in zip(boxes, scores, labels):
            x1, y1, x2, y2 = box.tolist()
            confidence = score.item()
            query_idx = label_idx.item()

            if query_idx >= len(text_queries):
                continue

            source_label = text_queries[query_idx]
            ingredient_id = prompt_to_id.get(source_label.lower())

            if ingredient_id is None:
                continue

            # Normalize bbox to [0, 1]
            w, h = img.size
            bbox = BBox(
                x1=max(0.0, x1 / w),
                y1=max(0.0, y1 / h),
                x2=min(1.0, x2 / w),
                y2=min(1.0, y2 / h),
            )

            if not bbox.is_valid():
                continue

            candidates = [
                IngredientCandidate(
                    ingredient_id=ingredient_id,
                    confidence=confidence,
                    source_label=source_label,
                )
            ]

            detections.append(
                Detection(bbox=bbox, candidates=candidates)
            )

        return detections
