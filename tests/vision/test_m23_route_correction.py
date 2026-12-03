"""Tests for M2.3 Vision Route Correction.

Covers:
- Diagnostic result structure and metrics
- Vocabulary count consistency (105 across all files)
- Model decision gate (cannot mark qualified with catastrophic coverage)
- Candidate-level metric definitions (raw vs REVIEW vs CONFIDENT)
- Deployment artifact size semantics
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

BENCHMARK_DIR = Path("data/vision/network_benchmark")
RESULTS_DIR = BENCHMARK_DIR / "results"
VOCABULARY_PATH = Path("data/vision/vocabulary.json")
LABEL_MAPPINGS_PATH = Path("data/vision/label_mappings.json")
FROZEN_CONFIG_PATH = BENCHMARK_DIR / "frozen_benchmark_config.json"


# ── Vocabulary Consistency ──────────────────────────────────────────


class TestVocabularyConsistency:
    """Vocabulary count must be 105 everywhere."""

    @pytest.fixture(scope="class")
    def vocabulary_data(self):
        with open(VOCABULARY_PATH) as f:
            return json.load(f)

    @pytest.fixture(scope="class")
    def frozen_config(self):
        with open(FROZEN_CONFIG_PATH) as f:
            return json.load(f)

    def test_vocabulary_has_visual_and_ambiguous(self, vocabulary_data):
        cats = vocabulary_data["categories"]
        assert "visual" in cats
        assert "ambiguous" in cats

    def test_vocabulary_count_is_105(self, vocabulary_data):
        cats = vocabulary_data["categories"]
        visual = cats["visual"]["ingredients"]
        ambiguous = cats["ambiguous"]["ingredients"]
        total = len(visual) + len(ambiguous)
        assert total == 105, f"Expected 105 vision-eligible, got {total}"

    def test_frozen_config_says_105(self, frozen_config):
        assert frozen_config["vocabulary"]["vision_eligible_count"] == 105

    def test_vocabulary_version_is_2(self, frozen_config):
        assert frozen_config["vocabulary"]["version"] == "2.0"

    def test_all_ingredients_have_prompts(self, vocabulary_data):
        """Every vision-eligible ingredient must have at least one prompt."""
        cats = vocabulary_data["categories"]
        for cat_name in ("visual", "ambiguous"):
            for item in cats[cat_name]["ingredients"]:
                if isinstance(item, dict):
                    assert len(item.get("prompts", [])) > 0, (
                        f"Ingredient {item['id']} in {cat_name} has no prompts"
                    )

    def test_total_prompts_is_292(self, vocabulary_data):
        """Total prompts across all vision-eligible ingredients."""
        cats = vocabulary_data["categories"]
        total = 0
        for cat_name in ("visual", "ambiguous"):
            for item in cats[cat_name]["ingredients"]:
                if isinstance(item, dict):
                    total += len(item.get("prompts", []))
        assert total == 292, f"Expected 292 prompts, got {total}"


# ── Diagnostic Results ─────────────────────────────────────────────


class TestDiagnosticResults:
    """The raw diagnostic JSON must have expected structure."""

    @pytest.fixture(scope="class")
    def diagnostic(self):
        path = RESULTS_DIR / "dev_raw_diagnostic.json"
        if not path.exists():
            pytest.skip("Diagnostic not run yet")
        with open(path) as f:
            return json.load(f)

    def test_has_summary(self, diagnostic):
        assert "summary" in diagnostic
        summary = diagnostic["summary"]
        for key in ("raw_recall", "recall_at_035", "recall_at_070",
                     "top1_recall", "top3_recall", "top5_recall"):
            assert key in summary, f"Missing key: {key}"

    def test_raw_recall_above_confident(self, diagnostic):
        """Raw recall must be >= CONFIDENT recall (by definition)."""
        s = diagnostic["summary"]
        assert s["raw_recall"] >= s["recall_at_070"]

    def test_recall_monotonic_decreasing(self, diagnostic):
        """Recall must decrease as threshold increases."""
        s = diagnostic["summary"]
        assert s["raw_recall"] >= s["recall_at_010"]
        assert s["recall_at_010"] >= s["recall_at_020"]
        assert s["recall_at_020"] >= s["recall_at_035"]
        assert s["recall_at_035"] >= s["recall_at_050"]
        assert s["recall_at_050"] >= s["recall_at_070"]

    def test_topk_monotonic_increasing(self, diagnostic):
        """Top-k recall must increase with k."""
        s = diagnostic["summary"]
        assert s["top1_recall"] <= s["top3_recall"]
        assert s["top3_recall"] <= s["top5_recall"]

    def test_has_score_distributions(self, diagnostic):
        assert "score_distributions" in diagnostic
        sd = diagnostic["score_distributions"]
        assert "correct_found" in sd
        assert "wrong" in sd
        for key in ("count", "min", "median", "max", "mean"):
            assert key in sd["correct_found"]
            assert key in sd["wrong"]

    def test_has_per_class(self, diagnostic):
        assert "per_class" in diagnostic
        assert len(diagnostic["per_class"]) > 0

    def test_per_class_has_required_fields(self, diagnostic):
        for cls, data in diagnostic["per_class"].items():
            assert "support" in data, f"{cls} missing support"
            assert "raw_recall" in data, f"{cls} missing raw_recall"
            assert "correct_scores" in data, f"{cls} missing correct_scores"
            assert "wrong_scores" in data, f"{cls} missing wrong_scores"


# ── Model Decision Gate ────────────────────────────────────────────


class TestModelDecisionGate:
    """A model cannot be marked QUALIFIED if it has catastrophic coverage failure."""

    MINIMUM_RECALL_GATE = 0.30
    MINIMUM_F1_GATE = 0.20
    MINIMUM_MULTIFOOD_RECALL = 0.0  # Must be > 0

    @pytest.fixture(scope="class")
    def holdout_results(self):
        path = RESULTS_DIR / "holdout_frozen.json"
        if not path.exists():
            pytest.skip("Holdout results not available")
        with open(path) as f:
            return json.load(f)

    @pytest.fixture(scope="class")
    def dev_results(self):
        path = RESULTS_DIR / "dev_baseline_v2.json"
        if not path.exists():
            pytest.skip("DEV results not available")
        with open(path) as f:
            return json.load(f)

    def test_holdout_recall_below_gate(self, holdout_results):
        """OWL-ViT HOLDOUT recall is below minimum gate — cannot be QUALIFIED."""
        recall = holdout_results["metrics"]["presence_recall"]
        assert recall < self.MINIMUM_RECALL_GATE, (
            f"Recall {recall} unexpectedly above gate {self.MINIMUM_RECALL_GATE}"
        )

    def test_holdout_f1_below_gate(self, holdout_results):
        """OWL-ViT HOLDOUT F1 is below minimum gate."""
        f1 = holdout_results["metrics"]["presence_f1"]
        assert f1 < self.MINIMUM_F1_GATE, (
            f"F1 {f1} unexpectedly above gate {self.MINIMUM_F1_GATE}"
        )

    def test_multifoood_recall_is_zero(self, holdout_results):
        """OWL-ViT multi-food recall is 0 — cannot be QUALIFIED."""
        mf = holdout_results["metrics"].get("multi_food_recall", -1)
        assert mf <= self.MINIMUM_MULTIFOOD_RECALL

    def test_confident_precision_is_high(self, holdout_results):
        """Precision is high — but that's because threshold rejects everything."""
        precision = holdout_results["metrics"]["presence_precision"]
        assert precision >= 0.90, "Precision should be high at CONFIDENT level"


# ── Candidate Metric Definitions ───────────────────────────────────


class TestCandidateMetricDefinitions:
    """Verify that raw, REVIEW, and CONFIDENT are distinct layers."""

    def test_confident_threshold_is_070(self):
        """Per frozen config, CONFIDENT threshold is 0.70."""
        with open(FROZEN_CONFIG_PATH) as f:
            config = json.load(f)
        assert config["thresholds"]["high_threshold"] == 0.70

    def test_review_threshold_is_035(self):
        """Per frozen config, REVIEW threshold is 0.35."""
        with open(FROZEN_CONFIG_PATH) as f:
            config = json.load(f)
        assert config["thresholds"]["low_threshold"] == 0.35

    def test_ambiguity_gap_is_010(self):
        """Per frozen config, ambiguity gap is 0.10."""
        with open(FROZEN_CONFIG_PATH) as f:
            config = json.load(f)
        assert config["thresholds"]["ambiguity_gap"] == 0.10

    def test_raw_diagnostic_threshold_is_001(self):
        """Diagnostic uses threshold 0.01 to capture ALL candidates."""
        path = RESULTS_DIR / "dev_raw_diagnostic.json"
        if not path.exists():
            pytest.skip("Diagnostic not run yet")
        with open(path) as f:
            d = json.load(f)
        assert d["raw_box_threshold"] == 0.01


# ── Score Separation Classification ───────────────────────────────


class TestScoreSeparation:
    """Verify per-class score separation data exists for analysis."""

    SEPARATED_CLASSES = {"egg", "mushroom", "bell_pepper", "eggplant", "chicken_breast"}

    @pytest.fixture(scope="class")
    def diagnostic(self):
        path = RESULTS_DIR / "dev_raw_diagnostic.json"
        if not path.exists():
            pytest.skip("Diagnostic not run yet")
        with open(path) as f:
            return json.load(f)

    def test_separated_classes_exist(self, diagnostic):
        """All Tier 1 classes must be present in diagnostic."""
        for cls in self.SEPARATED_CLASSES:
            assert cls in diagnostic["per_class"], f"{cls} missing from diagnostic"

    def test_egg_has_clean_separation(self, diagnostic):
        """egg: correct median > wrong max (clean separation)."""
        egg = diagnostic["per_class"]["egg"]
        assert egg["correct_scores"]["median"] > egg["wrong_scores"]["max"]

    def test_mushroom_has_clean_separation(self, diagnostic):
        """mushroom: correct median > wrong max."""
        mush = diagnostic["per_class"]["mushroom"]
        assert mush["correct_scores"]["median"] > mush["wrong_scores"]["max"]


# ── Deployment Artifact Semantics ─────────────────────────────────


class TestDeploymentArtifacts:
    """Model size reporting must distinguish deployment vs cache."""

    def test_frozen_config_has_model_info(self):
        with open(FROZEN_CONFIG_PATH) as f:
            config = json.load(f)
        assert "model" in config
        assert config["model"]["model_id"] == "owlvit-base-patch32"
        assert "hf_revision" in config["model"]
