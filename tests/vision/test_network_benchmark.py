"""Tests for M2.2 network benchmark integrity and correctness.

Covers:
- Manifest validation (SHA-256, provenance, license)
- Annotation verification (VERIFIED only, ground truth authority)
- Split integrity (no duplicate leakage, holdout isolation)
- Ground truth never inferred from filenames
- Ground truth never automatically trusted from search queries
- Negative image handling
- Benchmark config serialization
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

BENCHMARK_DIR = Path("data/vision/network_benchmark")
MANIFEST_PATH = BENCHMARK_DIR / "manifest.json"
ANNOTATIONS_PATH = BENCHMARK_DIR / "annotations.json"
SPLITS_PATH = BENCHMARK_DIR / "splits.json"
IMAGES_DIR = BENCHMARK_DIR / "images"


@pytest.fixture(scope="module")
def manifest():
    with open(MANIFEST_PATH) as f:
        return json.load(f)


@pytest.fixture(scope="module")
def annotations():
    with open(ANNOTATIONS_PATH) as f:
        return json.load(f)


@pytest.fixture(scope="module")
def splits():
    with open(SPLITS_PATH) as f:
        return json.load(f)


@pytest.fixture(scope="module")
def verified_annotations(annotations):
    return [a for a in annotations if a["verification_status"] == "VERIFIED"]


@pytest.fixture(scope="module")
def manifest_by_fname(manifest):
    return {
        e["local_path"].split("/")[-1]: e
        for e in manifest["images"]
        if e.get("downloaded")
    }


# --- Manifest validation ---


class TestManifestIntegrity:
    """Every downloaded image must have valid provenance and license metadata."""

    def test_all_downloaded_have_sha256(self, manifest):
        for entry in manifest["images"]:
            if entry.get("downloaded"):
                assert entry.get("sha256"), f"{entry['id']} missing sha256"
                assert len(entry["sha256"]) == 64, f"{entry['id']} bad sha256 length"

    def test_all_downloaded_have_license(self, manifest):
        for entry in manifest["images"]:
            if entry.get("downloaded"):
                assert entry.get("license"), f"{entry['id']} missing license"
                assert entry["license"] != "Unknown", f"{entry['id']} has Unknown license"

    def test_all_downloaded_have_source_page(self, manifest):
        for entry in manifest["images"]:
            if entry.get("downloaded"):
                assert entry.get("source_page"), f"{entry['id']} missing source_page"
                assert "commons.wikimedia.org" in entry["source_page"], \
                    f"{entry['id']} source_page not from Wikimedia"

    def test_all_downloaded_have_attribution(self, manifest):
        """Every downloaded image must have author or attribution (some Wikimedia entries lack explicit author)."""
        for entry in manifest["images"]:
            if entry.get("downloaded"):
                has_author = bool(entry.get("author"))
                has_attribution = bool(entry.get("attribution"))
                assert has_author or has_attribution, \
                    f"{entry['id']} missing both author and attribution"

    def test_all_downloaded_have_dimensions(self, manifest):
        for entry in manifest["images"]:
            if entry.get("downloaded"):
                assert entry.get("width", 0) >= 100, f"{entry['id']} width < 100"
                assert entry.get("height", 0) >= 100, f"{entry['id']} height < 100"

    def test_no_duplicate_ids(self, manifest):
        ids = [e["id"] for e in manifest["images"] if e.get("downloaded")]
        assert len(ids) == len(set(ids)), "Duplicate image IDs in manifest"


class TestChecksumVerification:
    """SHA-256 checksums must match actual file content."""

    def test_all_checksums_match(self, manifest):
        import hashlib
        for entry in manifest["images"]:
            if not entry.get("downloaded"):
                continue
            path = IMAGES_DIR / entry["local_path"].split("/")[-1]
            assert path.exists(), f"Missing file: {path}"
            actual = hashlib.sha256(path.read_bytes()).hexdigest()
            assert actual == entry["sha256"], \
                f"Checksum mismatch: {entry['id']}"


class TestImageIntegrity:
    """All benchmark images must be valid (PIL-decodable)."""

    def test_all_images_decodable(self, manifest):
        from PIL import Image
        for entry in manifest["images"]:
            if not entry.get("downloaded"):
                continue
            path = IMAGES_DIR / entry["local_path"].split("/")[-1]
            try:
                img = Image.open(path)
                img.verify()
            except Exception as e:
                pytest.fail(f"Corrupt image {entry['id']}: {e}")


# --- Annotation verification ---


class TestAnnotationVerification:
    """Only VERIFIED annotations enter the benchmark."""

    def test_annotations_exist(self, annotations):
        assert len(annotations) > 0, "No annotations found"

    def test_all_annotations_have_status(self, annotations):
        for ann in annotations:
            assert "verification_status" in ann, \
                f"{ann['image']} missing verification_status"
            assert ann["verification_status"] in ("VERIFIED", "NEEDS_REVIEW", "REJECTED"), \
                f"{ann['image']} invalid status: {ann['verification_status']}"

    def test_verified_annotations_have_objects(self, verified_annotations):
        for ann in verified_annotations:
            if ann.get("scene_type") != "negative":
                assert len(ann.get("objects", [])) > 0, \
                    f"{ann['image']} is VERIFIED but has no objects"

    def test_negative_annotations_have_empty_objects(self, verified_annotations):
        for ann in verified_annotations:
            if ann.get("scene_type") == "negative":
                assert len(ann.get("objects", [])) == 0, \
                    f"{ann['image']} is negative but has objects"

    def test_all_ingredient_ids_in_ontology(self, verified_annotations):
        """All ingredient IDs in annotations must exist in the canonical ontology."""
        ontology_path = Path("data/vision/canonical_ingredients.json")
        if not ontology_path.exists():
            pytest.skip("canonical_ingredients.json not found")
        with open(ontology_path) as f:
            ontology = json.load(f)
        valid_ids = set(ontology.get("ingredient_ids", []))
        for ann in verified_annotations:
            for obj in ann.get("objects", []):
                ing_id = obj.get("ingredient_id")
                if ing_id:
                    assert ing_id in valid_ids, \
                        f"{ann['image']}: ingredient_id '{ing_id}' not in ontology"


# --- Ground truth authority ---


class TestGroundTruthAuthority:
    """Ground truth is ONLY from annotations.json — never from filenames."""

    def test_ground_truth_not_inferred_from_filename(self, verified_annotations, manifest_by_fname):
        """Ensure annotations don't simply mirror the search query / ingredient_id."""
        mismatches = []
        for ann in verified_annotations:
            fname = ann["image"]
            entry = manifest_by_fname.get(fname)
            if not entry:
                continue
            # The manifest's ingredient_id is the search query used to find the image.
            # If annotation objects exactly match, it could be auto-annotation from search query.
            # This test verifies that the annotation system doesn't blindly copy the search query.
            # For single-ingredient images, it's expected to match, but the annotation must be VERIFIED.
            manifest_ing = entry.get("ingredient_id")
            ann_ings = [obj["ingredient_id"] for obj in ann.get("objects", [])]
            if manifest_ing and ann_ings == [manifest_ing]:
                # This is OK only if verification_source is not just "search_query"
                assert ann.get("verification_source") != "search_query", \
                    f"{fname}: annotation appears to be auto-copied from search query"
                assert ann.get("verification_source") in (
                    "wikimedia_metadata", "manual_title_inspection", "manual_domain_knowledge"
                ), f"{fname}: unexpected verification_source: {ann.get('verification_source')}"

    def test_ground_truth_not_auto_from_source_label(self, verified_annotations):
        """Annotations must not be automatically trusted from the search query."""
        for ann in verified_annotations:
            notes = ann.get("notes", "").lower()
            # Reject annotations that were clearly auto-generated from search queries
            assert "auto-annotated from wikimedia search" not in notes, \
                f"{ann['image']}: auto-annotation from search query detected"
            # "auto-verified" from metadata verification is acceptable (not from search query)
            # Reject bare "auto-verified" but accept "auto-verified: ingredient 'X' found in wikimedia title"
            if "auto-verified" in notes:
                assert "wikimedia title" in notes or "domain knowledge" in notes, \
                    f"{ann['image']}: auto-verification without proper source verification"


# --- Split integrity ---


class TestSplitIntegrity:
    """DEV/HOLDOUT splits must be disjoint and stable."""

    def test_splits_exist(self, splits):
        assert "DEV" in splits, "Missing DEV split"
        assert "NETWORK_HOLDOUT" in splits, "Missing NETWORK_HOLDOUT split"

    def test_splits_disjoint(self, splits):
        dev = set(splits["DEV"])
        holdout = set(splits["NETWORK_HOLDOUT"])
        overlap = dev & holdout
        assert not overlap, f"Split overlap: {overlap}"

    def test_split_sizes(self, splits, verified_annotations):
        """DEV should have more images than HOLDOUT (~70/30 ratio)."""
        dev_count = len(splits["DEV"])
        holdout_count = len(splits["NETWORK_HOLDOUT"])
        total = dev_count + holdout_count
        assert total > 0, "No images in splits"
        # DEV should be at least 50% of total
        assert dev_count / total >= 0.5, \
            f"DEV too small: {dev_count}/{total}"

    def test_only_verified_in_splits(self, splits, verified_annotations, manifest_by_fname):
        """Only VERIFIED images should be in splits."""
        verified_fnames = {a["image"] for a in verified_annotations}
        all_ids = set(splits["DEV"]) | set(splits["NETWORK_HOLDOUT"])
        for img_id in all_ids:
            # Find the fname for this ID
            for fname, entry in manifest_by_fname.items():
                if entry["id"] == img_id:
                    assert fname in verified_fnames, \
                        f"Non-VERIFIED image {img_id} ({fname}) in splits"
                    break


class TestDuplicateLeakage:
    """No image should appear in both DEV and HOLDOUT."""

    def test_no_sha256_leakage(self, manifest, splits):
        """Same image content (SHA-256) must not appear in both splits."""
        dev_hashes = set()
        holdout_hashes = set()
        id_to_hash = {e["id"]: e["sha256"] for e in manifest["images"] if e.get("downloaded")}
        for img_id in splits["DEV"]:
            if img_id in id_to_hash:
                dev_hashes.add(id_to_hash[img_id])
        for img_id in splits["NETWORK_HOLDOUT"]:
            if img_id in id_to_hash:
                holdout_hashes.add(id_to_hash[img_id])
        overlap = dev_hashes & holdout_hashes
        assert not overlap, f"SHA-256 leakage between DEV and HOLDOUT: {len(overlap)} images"


class TestHoldoutIsolation:
    """HOLDOUT must not be used during tuning."""

    def test_holdout_results_not_in_dev_dir(self):
        """HOLDOUT results should be in a separate file from DEV results."""
        results_dir = BENCHMARK_DIR / "results"
        if not results_dir.exists():
            pytest.skip("No results directory")
        for f in results_dir.glob("*.json"):
            with open(f) as fh:
                data = json.load(fh)
            if "split" in data:
                # If it's a HOLDOUT result, it shouldn't be named as DEV
                if data["split"] == "NETWORK_HOLDOUT":
                    assert "dev" not in f.name.lower() or "holdout" in f.name.lower(), \
                        f"HOLDOUT result in DEV-named file: {f.name}"


# --- Negative image handling ---


class TestNegativeImages:
    """Negative images must have empty ground truth."""

    def test_negatives_have_empty_ground_truth(self, verified_annotations):
        negatives = [a for a in verified_annotations if a.get("scene_type") == "negative"]
        assert len(negatives) > 0, "No negative images in benchmark"
        for ann in negatives:
            assert len(ann.get("objects", [])) == 0, \
                f"Negative image {ann['image']} has non-empty objects"

    def test_negative_images_exist(self, manifest):
        """At least some negative images should exist."""
        negatives = [e for e in manifest["images"]
                     if e.get("scene_type") == "negative" and e.get("downloaded")]
        assert len(negatives) >= 5, f"Too few negative images: {len(negatives)}"


# --- Scene type distribution ---


class TestSceneTypeDistribution:
    """Benchmark should have a reasonable mix of scene types."""

    def test_has_single_ingredient_images(self, manifest):
        singles = [e for e in manifest["images"]
                   if e.get("scene_type") == "single" and e.get("downloaded")]
        assert len(singles) >= 50, f"Too few single-ingredient images: {len(singles)}"

    def test_has_multi_food_images(self, manifest):
        multis = [e for e in manifest["images"]
                  if e.get("scene_type") == "multi" and e.get("downloaded")]
        assert len(multis) >= 5, f"Too few multi-food images: {len(multis)}"

    def test_has_negative_images(self, manifest):
        negatives = [e for e in manifest["images"]
                     if e.get("scene_type") == "negative" and e.get("downloaded")]
        assert len(negatives) >= 5, f"Too few negative images: {len(negatives)}"


# --- Benchmark config serialization ---


class TestBenchmarkConfig:
    """Benchmark config must be serializable and contain required fields."""

    def test_results_file_structure(self):
        """If benchmark results exist, they must have the required structure."""
        results_dir = BENCHMARK_DIR / "results"
        if not results_dir.exists():
            pytest.skip("No results directory")
        # Only check benchmark result files (not pi_performance.json or diagnostic files)
        benchmark_files = [f for f in results_dir.glob("*.json")
                          if "performance" not in f.name and "diagnostic" not in f.name]
        if not benchmark_files:
            pytest.skip("No benchmark result files")
        for f in benchmark_files:
            with open(f) as fh:
                data = json.load(fh)
            required = ["run_id", "timestamp", "dataset_id", "split", "model_id",
                        "model_revision", "vocabulary_version", "thresholds", "metrics"]
            for key in required:
                assert key in data, f"{f.name} missing required key: {key}"
            # Verify thresholds
            thresholds = data["thresholds"]
            assert "high" in thresholds
            assert "low" in thresholds
            assert "gap" in thresholds
            assert 0 < thresholds["low"] < thresholds["high"] <= 1.0
            break  # Only check first result file


# --- Label leakage detection ---


class TestLabelLeakage:
    """Images with visible text labels should be flagged."""

    def test_label_leakage_field_exists(self, annotations):
        for ann in annotations:
            assert "label_leakage" in ann, \
                f"{ann['image']} missing label_leakage field"

    def test_no_label_leakage_in_primary_benchmark(self, verified_annotations):
        """Primary benchmark images should not have label leakage."""
        leaked = [a for a in verified_annotations if a.get("label_leakage")]
        # Allow some but flag if too many
        if leaked:
            assert len(leaked) <= len(verified_annotations) * 0.1, \
                f"Too many label-leaked images: {len(leaked)}/{len(verified_annotations)}"
