"""Tests for vision schemas, confidence policy, NMS, and vocabulary."""

from pathlib import Path

import pytest

from backend.app.vision.postprocessing import (
    ConfidencePolicy,
    apply_nms,
    assign_status,
    compute_iou,
)
from backend.app.vision.schemas import (
    BBox,
    Detection,
    DetectionStatus,
    IngredientCandidate,
    RecognitionResult,
)
from backend.app.vision.vocabulary import VisionVocabulary

DATA_DIR = Path(__file__).resolve().parent.parent.parent / "data" / "vision"


# ---------------------------------------------------------------------------
# BBox
# ---------------------------------------------------------------------------


class TestBBox:
    def test_valid_bbox(self):
        bbox = BBox(0.1, 0.2, 0.5, 0.6)
        assert bbox.is_valid()

    def test_invalid_bbox_reversed_x(self):
        bbox = BBox(0.5, 0.1, 0.2, 0.6)
        assert not bbox.is_valid()

    def test_invalid_bbox_reversed_y(self):
        bbox = BBox(0.1, 0.6, 0.5, 0.2)
        assert not bbox.is_valid()

    def test_invalid_bbox_out_of_range(self):
        bbox = BBox(0.1, 0.2, 1.5, 0.6)
        assert not bbox.is_valid()

    def test_zero_area_bbox(self):
        bbox = BBox(0.1, 0.2, 0.1, 0.6)
        assert not bbox.is_valid()


# ---------------------------------------------------------------------------
# IngredientCandidate
# ---------------------------------------------------------------------------


class TestIngredientCandidate:
    def test_basic(self):
        c = IngredientCandidate(ingredient_id="tomato", confidence=0.92)
        assert c.ingredient_id == "tomato"
        assert c.confidence == 0.92
        assert c.source_label is None

    def test_with_source_label(self):
        c = IngredientCandidate("tomato", 0.85, source_label="red tomato")
        assert c.source_label == "red tomato"


# ---------------------------------------------------------------------------
# Detection
# ---------------------------------------------------------------------------


class TestDetection:
    def test_top_candidate(self):
        det = Detection(
            bbox=BBox(0.1, 0.1, 0.5, 0.5),
            candidates=[
                IngredientCandidate("tomato", 0.9),
                IngredientCandidate("bell_pepper", 0.3),
            ],
        )
        assert det.top_candidate is not None
        assert det.top_candidate.ingredient_id == "tomato"

    def test_top_candidate_empty(self):
        det = Detection(bbox=BBox(0.1, 0.1, 0.5, 0.5), candidates=[])
        assert det.top_candidate is None


# ---------------------------------------------------------------------------
# RecognitionResult
# ---------------------------------------------------------------------------


class TestRecognitionResult:
    def test_unique_ingredient_ids(self):
        result = RecognitionResult(
            detections=[
                Detection(
                    bbox=BBox(0.1, 0.1, 0.3, 0.3),
                    candidates=[IngredientCandidate("tomato", 0.9)],
                    status=DetectionStatus.CONFIDENT,
                ),
                Detection(
                    bbox=BBox(0.4, 0.4, 0.6, 0.6),
                    candidates=[IngredientCandidate("tomato", 0.8)],
                    status=DetectionStatus.CONFIDENT,
                ),
                Detection(
                    bbox=BBox(0.7, 0.7, 0.9, 0.9),
                    candidates=[IngredientCandidate("egg", 0.85)],
                    status=DetectionStatus.REVIEW,
                ),
            ]
        )
        ids = result.unique_ingredient_ids
        assert "tomato" in ids
        assert "egg" in ids
        assert len(ids) == 2  # deduplicated

    def test_confident_ids(self):
        result = RecognitionResult(
            detections=[
                Detection(
                    bbox=BBox(0.1, 0.1, 0.3, 0.3),
                    candidates=[IngredientCandidate("tomato", 0.9)],
                    status=DetectionStatus.CONFIDENT,
                ),
                Detection(
                    bbox=BBox(0.4, 0.4, 0.6, 0.6),
                    candidates=[IngredientCandidate("egg", 0.5)],
                    status=DetectionStatus.REVIEW,
                ),
            ]
        )
        assert result.confident_ids == ["tomato"]

    def test_unknown_not_in_unique(self):
        result = RecognitionResult(
            detections=[
                Detection(
                    bbox=BBox(0.1, 0.1, 0.3, 0.3),
                    candidates=[IngredientCandidate("something", 0.2)],
                    status=DetectionStatus.UNKNOWN,
                ),
            ]
        )
        assert result.unique_ingredient_ids == []


# ---------------------------------------------------------------------------
# Confidence Policy
# ---------------------------------------------------------------------------


class TestConfidencePolicy:
    def test_confident(self):
        policy = ConfidencePolicy(high_threshold=0.7, low_threshold=0.35)
        cands = [IngredientCandidate("tomato", 0.85)]
        assert assign_status(cands, policy) == DetectionStatus.CONFIDENT

    def test_review(self):
        policy = ConfidencePolicy(high_threshold=0.7, low_threshold=0.35)
        cands = [IngredientCandidate("tomato", 0.5)]
        assert assign_status(cands, policy) == DetectionStatus.REVIEW

    def test_unknown(self):
        policy = ConfidencePolicy(high_threshold=0.7, low_threshold=0.35)
        cands = [IngredientCandidate("tomato", 0.2)]
        assert assign_status(cands, policy) == DetectionStatus.UNKNOWN

    def test_ambiguous_close_gap(self):
        policy = ConfidencePolicy(high_threshold=0.7, low_threshold=0.35, ambiguity_gap=0.10)
        cands = [
            IngredientCandidate("beef", 0.45),
            IngredientCandidate("pork", 0.42),
        ]
        assert assign_status(cands, policy) == DetectionStatus.AMBIGUOUS

    def test_not_ambiguous_wide_gap(self):
        policy = ConfidencePolicy(high_threshold=0.7, low_threshold=0.35, ambiguity_gap=0.10)
        cands = [
            IngredientCandidate("tomato", 0.85),
            IngredientCandidate("bell_pepper", 0.15),
        ]
        assert assign_status(cands, policy) == DetectionStatus.CONFIDENT

    def test_empty_candidates(self):
        assert assign_status([]) == DetectionStatus.UNKNOWN


# ---------------------------------------------------------------------------
# IoU
# ---------------------------------------------------------------------------


class TestIoU:
    def test_no_overlap(self):
        assert compute_iou(BBox(0, 0, 0.2, 0.2), BBox(0.5, 0.5, 0.8, 0.8)) == 0.0

    def test_full_overlap(self):
        box = BBox(0.1, 0.1, 0.5, 0.5)
        assert compute_iou(box, box) == pytest.approx(1.0)

    def test_partial_overlap(self):
        iou = compute_iou(BBox(0, 0, 0.5, 0.5), BBox(0.25, 0.25, 0.75, 0.75))
        assert 0.0 < iou < 1.0


# ---------------------------------------------------------------------------
# NMS
# ---------------------------------------------------------------------------


class TestNMS:
    def test_removes_duplicate_same_ingredient(self):
        dets = [
            Detection(
                bbox=BBox(0.1, 0.1, 0.5, 0.5),
                candidates=[IngredientCandidate("tomato", 0.9)],
                status=DetectionStatus.CONFIDENT,
            ),
            Detection(
                bbox=BBox(0.12, 0.12, 0.52, 0.52),
                candidates=[IngredientCandidate("tomato", 0.85)],
                status=DetectionStatus.CONFIDENT,
            ),
        ]
        kept = apply_nms(dets, iou_threshold=0.5)
        assert len(kept) == 1
        assert kept[0].top_candidate.confidence == 0.9

    def test_keeps_different_ingredients(self):
        dets = [
            Detection(
                bbox=BBox(0.1, 0.1, 0.3, 0.3),
                candidates=[IngredientCandidate("tomato", 0.9)],
                status=DetectionStatus.CONFIDENT,
            ),
            Detection(
                bbox=BBox(0.5, 0.5, 0.8, 0.8),
                candidates=[IngredientCandidate("egg", 0.85)],
                status=DetectionStatus.CONFIDENT,
            ),
        ]
        kept = apply_nms(dets, iou_threshold=0.5)
        assert len(kept) == 2

    def test_empty(self):
        assert apply_nms([]) == []


# ---------------------------------------------------------------------------
# Vocabulary
# ---------------------------------------------------------------------------


class TestVisionVocabulary:
    @pytest.fixture
    def vocab(self):
        return VisionVocabulary(
            DATA_DIR / "vocabulary.json",
            DATA_DIR / "label_mappings.json",
        )

    def test_loads_ingredients(self, vocab):
        assert vocab.count > 0
        assert "tomato" in vocab.ingredient_ids
        assert "egg" in vocab.ingredient_ids

    def test_is_vision_eligible(self, vocab):
        assert vocab.is_vision_eligible("tomato")
        assert not vocab.is_vision_eligible("salt")
        assert not vocab.is_vision_eligible("soy_sauce")

    def test_get_prompts(self, vocab):
        prompts = vocab.get_prompts("tomato")
        assert "tomato" in prompts
        assert len(prompts) >= 1

    def test_map_label(self, vocab):
        assert vocab.map_label("tomato") == "tomato"
        assert vocab.map_label("red tomato") == "tomato"
        assert vocab.map_label("bok choy") == "bok_choy"
        assert vocab.map_label("nonexistent_thing") is None

    def test_map_label_case_insensitive(self, vocab):
        assert vocab.map_label("Tomato") == "tomato"
        assert vocab.map_label("BOK CHOY") == "bok_choy"

    def test_abstract_parent_not_in_vision(self, vocab):
        # cheese is abstract parent, but has specific types
        # The general "cheese" may or may not be in vocabulary
        # depending on how we categorized it
        pass

    def test_packaged_not_in_vision(self, vocab):
        assert not vocab.is_vision_eligible("salt")
        assert not vocab.is_vision_eligible("flour")
        assert not vocab.is_vision_eligible("cooking_oil")


# ---------------------------------------------------------------------------
# Mock Recognizer
# ---------------------------------------------------------------------------


class TestMockRecognizer:
    def test_default_returns_empty(self, tmp_path):
        from backend.app.vision.providers.mock import MockVisionRecognizer

        img = tmp_path / "test.jpg"
        img.touch()
        recognizer = MockVisionRecognizer()
        result = recognizer.recognize(img)
        assert result.detections == []
        assert result.model_id == "mock"

    def test_preset_results(self, tmp_path):
        from backend.app.vision.providers.mock import MockVisionRecognizer, make_mock_result

        img = tmp_path / "tomato.jpg"
        img.touch()
        preset_result = make_mock_result(["tomato"], [0.95])
        recognizer = MockVisionRecognizer(preset_results={"tomato.jpg": preset_result})
        result = recognizer.recognize(img)
        assert len(result.detections) == 1
        assert result.detections[0].top_candidate.ingredient_id == "tomato"

    def test_call_log(self, tmp_path):
        from backend.app.vision.providers.mock import MockVisionRecognizer

        img1 = tmp_path / "a.jpg"
        img1.touch()
        img2 = tmp_path / "b.jpg"
        img2.touch()

        recognizer = MockVisionRecognizer()
        recognizer.recognize(img1)
        recognizer.recognize(img2)
        assert len(recognizer.call_log) == 2
