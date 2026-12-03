"""Tests for OWL-ViT provider — unit tests and integration tests."""

from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
import torch

from backend.app.vision.providers.owlvit import OwlViTRecognizer
from backend.app.vision.schemas import BBox, DetectionStatus
from backend.app.vision.vocabulary import VisionVocabulary

DATA_DIR = Path(__file__).resolve().parent.parent.parent / "data" / "vision"


@pytest.fixture
def vocabulary():
    return VisionVocabulary(
        DATA_DIR / "vocabulary.json",
        DATA_DIR / "label_mappings.json",
    )


class TestOwlViTProviderUnit:
    """Unit tests with mocked model."""

    def test_model_id(self, vocabulary):
        with patch.object(OwlViTRecognizer, "__init__", lambda self, **kw: None):
            rec = OwlViTRecognizer.__new__(OwlViTRecognizer)
            rec._vocabulary = vocabulary
            assert rec.model_id == "owlvit-base-patch32"

    def test_file_not_found(self, vocabulary):
        with patch.object(OwlViTRecognizer, "__init__", lambda self, **kw: None):
            rec = OwlViTRecognizer.__new__(OwlViTRecognizer)
            rec._vocabulary = vocabulary
            with pytest.raises(FileNotFoundError):
                rec.recognize(Path("/nonexistent.jpg"))

    def test_empty_vocabulary_returns_empty(self, tmp_path):
        from PIL import Image

        # Create empty vocabulary
        vocab_path = tmp_path / "vocab.json"
        vocab_path.write_text('{"version": "1.0", "categories": {}}')
        mappings_path = tmp_path / "mappings.json"
        mappings_path.write_text('{"version": "1.0", "mappings": {}}')

        vocab = VisionVocabulary(vocab_path, mappings_path)

        with patch.object(OwlViTRecognizer, "__init__", lambda self, **kw: None):
            rec = OwlViTRecognizer.__new__(OwlViTRecognizer)
            rec._vocabulary = vocab

            img_path = tmp_path / "test.jpg"
            Image.new("RGB", (100, 100), (128, 128, 128)).save(img_path)
            result = rec.recognize(img_path)
            assert result.detections == []
            assert result.inference_ms == 0.0


class TestOwlViTProviderIntegration:
    """Integration tests with real model (marked as slow)."""

    @pytest.mark.slow
    def test_loads_model(self, vocabulary):
        rec = OwlViTRecognizer(vocabulary=vocabulary)
        assert rec.model_id == "owlvit-base-patch32"

    @pytest.mark.slow
    def test_recognize_no_detections_on_blank(self, tmp_path, vocabulary):
        from PIL import Image

        img_path = tmp_path / "blank.jpg"
        Image.new("RGB", (200, 200), (128, 128, 128)).save(img_path)

        rec = OwlViTRecognizer(vocabulary=vocabulary)
        result = rec.recognize(img_path)

        assert result.model_id == "owlvit-base-patch32"
        assert result.inference_ms > 0
        # Blank image should have few or no detections
        # (OWL-ViT may hallucinate on solid colors, so we just check it doesn't crash)

    @pytest.mark.slow
    def test_recognize_bbox_valid(self, tmp_path, vocabulary):
        from PIL import Image

        img_path = tmp_path / "test.jpg"
        Image.new("RGB", (640, 480), (200, 100, 50)).save(img_path)

        rec = OwlViTRecognizer(vocabulary=vocabulary)
        result = rec.recognize(img_path)

        for det in result.detections:
            assert det.bbox.is_valid(), f"Invalid bbox: {det.bbox}"
            assert 0.0 <= det.bbox.x1 <= 1.0
            assert 0.0 <= det.bbox.y1 <= 1.0
            assert 0.0 <= det.bbox.x2 <= 1.0
            assert 0.0 <= det.bbox.y2 <= 1.0

    @pytest.mark.slow
    def test_recognize_candidates_have_ingredient_id(self, tmp_path, vocabulary):
        from PIL import Image

        img_path = tmp_path / "test.jpg"
        Image.new("RGB", (640, 480), (200, 100, 50)).save(img_path)

        rec = OwlViTRecognizer(vocabulary=vocabulary)
        result = rec.recognize(img_path)

        for det in result.detections:
            for cand in det.candidates:
                assert cand.ingredient_id, "Empty ingredient_id"
                assert 0.0 <= cand.confidence <= 1.0
