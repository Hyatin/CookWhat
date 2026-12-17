"""Tests for model manifest integrity and OWL-ViT reproducibility."""

import json
from pathlib import Path

import pytest

DATA_DIR = Path(__file__).resolve().parent.parent.parent / "data" / "vision"


@pytest.fixture
def manifest():
    path = DATA_DIR / "model_manifest.json"
    with open(path) as f:
        return json.load(f)


class TestModelManifest:
    """Model manifest structural and consistency checks."""

    def test_has_candidates(self, manifest):
        assert len(manifest["candidates"]) >= 2

    def test_owlvit_pinned_revision(self, manifest):
        """OWL-ViT must have a pinned HuggingFace revision, not 'latest'."""
        owlvit = next(
            c for c in manifest["candidates"] if c["model_id"] == "owlvit-base-patch32"
        )
        rev = owlvit.get("hf_revision", "")
        assert rev, "OWL-ViT must have hf_revision"
        assert len(rev) == 40, f"Expected 40-char git SHA, got: {rev}"
        assert rev != "latest", "Revision must not be 'latest'"

    def test_owlvit_status_not_production_selected(self, manifest):
        """Without accuracy benchmark, OWL-ViT cannot be PRODUCTION_SELECTED."""
        owlvit = next(
            c for c in manifest["candidates"] if c["model_id"] == "owlvit-base-patch32"
        )
        assert owlvit["status"] != "PRODUCTION_SELECTED", (
            "OWL-ViT cannot be PRODUCTION_SELECTED without accuracy benchmark"
        )
        assert owlvit["status"] == "PROVISIONAL_LEADING_CANDIDATE"

    def test_groundingdino_performance_rejected(self, manifest):
        gd = next(
            c for c in manifest["candidates"] if c["model_id"] == "groundingdino-swint"
        )
        assert gd["status"] == "PERFORMANCE_REJECTED"

    def test_yolo_world_license_rejected(self, manifest):
        yolo = next(
            c for c in manifest["candidates"] if c["model_id"] == "yolo-world-v2.1"
        )
        assert yolo["status"] == "LICENSE_REJECTED"

    def test_owlvit_artifacts_have_sha256(self, manifest):
        """OWL-ViT artifacts must have SHA-256 checksums."""
        owlvit = next(
            c for c in manifest["candidates"] if c["model_id"] == "owlvit-base-patch32"
        )
        artifacts = owlvit.get("artifacts", [])
        assert len(artifacts) >= 3, "Need at least weights, config, preprocessor"

        for art in artifacts:
            assert art.get("sha256"), f"{art['filename']} missing sha256"
            assert art.get("size_bytes", 0) > 0, f"{art['filename']} missing size"

    def test_owlvit_has_artifacts(self, manifest):
        """OWL-ViT must have model artifacts documented."""
        owlvit = next(
            c for c in manifest["candidates"] if c["model_id"] == "owlvit-base-patch32"
        )
        artifacts = owlvit.get("artifacts", [])
        filenames = [a["filename"] for a in artifacts]
        assert "model.safetensors" in filenames or "pytorch_model.bin" in filenames
        assert "config.json" in filenames

    def test_selected_candidate_null_or_provisional(self, manifest):
        """No candidate can be fully selected until accuracy passes."""
        selected = manifest.get("selected_candidate")
        assert selected is None, (
            "selected_candidate must be null until accuracy benchmark passes"
        )

    def test_groundingdino_has_sha256(self, manifest):
        gd = next(
            c for c in manifest["candidates"] if c["model_id"] == "groundingdino-swint"
        )
        assert gd["artifacts"][0]["sha256"]
        assert len(gd["artifacts"][0]["sha256"]) == 64


class TestOwlViTProviderReproducibility:
    """OWL-ViT provider must use pinned revision."""

    def test_provider_has_pinned_revision(self):
        from backend.app.vision.providers.owlvit import OwlViTRecognizer

        assert hasattr(OwlViTRecognizer, "HF_REVISION")
        rev = OwlViTRecognizer.HF_REVISION
        assert len(rev) == 40
        assert rev == "cbc355fb364588351c5d51c7f74465e8e7ec6f72"


class TestIntegrationGate:
    """Vision→Recommendation integration gates."""

    def test_real_image_integration_blocked_when_no_dataset(self):
        """Real-image integration must be BLOCKED when benchmark dataset is empty."""
        manifest_path = DATA_DIR / "benchmark_manifest.json"
        with open(manifest_path) as f:
            bm = json.load(f)
        if bm["image_count"] == 0:
            assert bm["status"] == "DATA_PENDING"
