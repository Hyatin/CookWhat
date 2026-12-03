"""Tests for VisionService — the orchestration layer."""

from pathlib import Path

import pytest
from PIL import Image

from backend.app.vision.postprocessing import ConfidencePolicy
from backend.app.vision.providers.mock import (
    MockVisionRecognizer,
    make_mock_detection,
    make_mock_result,
)
from backend.app.vision.schemas import (
    BBox,
    Detection,
    DetectionStatus,
    IngredientCandidate,
    RecognitionResult,
)
from backend.app.vision.service import VisionService
from backend.app.vision.vocabulary import VisionVocabulary

DATA_DIR = Path(__file__).resolve().parent.parent.parent / "data" / "vision"


def _make_test_image(path: Path, size: tuple[int, int] = (200, 200)):
    """Create a real test image file."""
    Image.new("RGB", size, (128, 128, 128)).save(path)


@pytest.fixture
def vocabulary():
    return VisionVocabulary(
        DATA_DIR / "vocabulary.json",
        DATA_DIR / "label_mappings.json",
    )


@pytest.fixture
def strict_policy():
    return ConfidencePolicy(high_threshold=0.8, low_threshold=0.5, ambiguity_gap=0.15)


class TestVisionService:
    def test_recognize_returns_result(self, tmp_path, vocabulary):
        img = tmp_path / "test.jpg"
        _make_test_image(img)
        recognizer = MockVisionRecognizer()
        service = VisionService(recognizer, vocabulary)
        result = service.recognize(img)
        assert isinstance(result, RecognitionResult)
        assert result.model_id == "mock"

    def test_recognize_assigns_status(self, tmp_path, vocabulary):
        img = tmp_path / "tomato.jpg"
        _make_test_image(img)

        mock_result = make_mock_result(["tomato"], [0.90])
        # Clear pre-set status so service assigns it
        for det in mock_result.detections:
            det.status = DetectionStatus.UNKNOWN

        recognizer = MockVisionRecognizer(preset_results={"tomato.jpg": mock_result})
        service = VisionService(recognizer, vocabulary)

        result = service.recognize(img)
        assert len(result.detections) == 1
        assert result.detections[0].status == DetectionStatus.CONFIDENT

    def test_recognize_and_accept_confident(self, tmp_path, vocabulary):
        img = tmp_path / "tomato.jpg"
        _make_test_image(img)

        mock_result = make_mock_result(["tomato", "egg"], [0.90, 0.85])
        for det in mock_result.detections:
            det.status = DetectionStatus.UNKNOWN

        recognizer = MockVisionRecognizer(preset_results={"tomato.jpg": mock_result})
        service = VisionService(recognizer, vocabulary)

        accepted, result = service.recognize_and_accept(img)
        assert "tomato" in accepted
        assert "egg" in accepted
        assert len(accepted) == 2

    def test_recognize_and_accept_filters_review(self, tmp_path, vocabulary):
        img = tmp_path / "ambiguous.jpg"
        _make_test_image(img)

        mock_result = RecognitionResult(
            detections=[
                make_mock_detection("tomato", 0.90),
                make_mock_detection("bell_pepper", 0.50),
            ],
            inference_ms=5.0,
            model_id="mock",
        )
        mock_result.detections[0].status = DetectionStatus.UNKNOWN
        mock_result.detections[1].status = DetectionStatus.UNKNOWN

        recognizer = MockVisionRecognizer(preset_results={"ambiguous.jpg": mock_result})
        policy = ConfidencePolicy(high_threshold=0.7, low_threshold=0.35)
        service = VisionService(recognizer, vocabulary, policy)

        accepted, result = service.recognize_and_accept(img)
        assert "tomato" in accepted
        assert "bell_pepper" not in accepted

    def test_recognize_applies_nms(self, tmp_path, vocabulary):
        img = tmp_path / "dup.jpg"
        _make_test_image(img)

        mock_result = RecognitionResult(
            detections=[
                Detection(
                    bbox=BBox(0.1, 0.1, 0.5, 0.5),
                    candidates=[IngredientCandidate("tomato", 0.9)],
                    status=DetectionStatus.UNKNOWN,
                ),
                Detection(
                    bbox=BBox(0.12, 0.12, 0.52, 0.52),
                    candidates=[IngredientCandidate("tomato", 0.85)],
                    status=DetectionStatus.UNKNOWN,
                ),
            ],
            inference_ms=5.0,
            model_id="mock",
        )

        recognizer = MockVisionRecognizer(preset_results={"dup.jpg": mock_result})
        service = VisionService(recognizer, vocabulary)

        result = service.recognize(img)
        assert len(result.detections) == 1  # NMS removed duplicate

    def test_recognize_keeps_different_ingredients(self, tmp_path, vocabulary):
        img = tmp_path / "multi.jpg"
        _make_test_image(img)

        mock_result = RecognitionResult(
            detections=[
                Detection(
                    bbox=BBox(0.1, 0.1, 0.3, 0.3),
                    candidates=[IngredientCandidate("tomato", 0.9)],
                    status=DetectionStatus.UNKNOWN,
                ),
                Detection(
                    bbox=BBox(0.5, 0.5, 0.8, 0.8),
                    candidates=[IngredientCandidate("egg", 0.85)],
                    status=DetectionStatus.UNKNOWN,
                ),
            ],
            inference_ms=5.0,
            model_id="mock",
        )

        recognizer = MockVisionRecognizer(preset_results={"multi.jpg": mock_result})
        service = VisionService(recognizer, vocabulary)

        result = service.recognize(img)
        assert len(result.detections) == 2

    def test_file_not_found(self, tmp_path, vocabulary):
        recognizer = MockVisionRecognizer()
        service = VisionService(recognizer, vocabulary)
        with pytest.raises(FileNotFoundError):
            service.recognize(tmp_path / "nonexistent.jpg")
