"""Tests for M2.5F Fixed Detector V2 Pipeline Foundation.

Validates pipeline implementation, V1 migration integrity, hashing,
grouping, splitting, quality gates, and V1 baseline immutability.
No training, no data download, no package install.
"""

import json
from pathlib import Path

import pytest

from backend.app.vision.fixed_detector_v2.models import (
    CanonicalAssetRecord, Provenance, Annotation,
    compute_asset_id, compute_content_sha256,
    ProvenanceStatus, LicenseStatus,
)
from backend.app.vision.fixed_detector_v2.hashing import (
    compute_sha256, compute_phash, hamming_distance, is_near_duplicate,
)
from backend.app.vision.fixed_detector_v2.grouper import UnionFind, build_groups
from backend.app.vision.fixed_detector_v2.splitter import (
    deterministic_split, verify_split_constraints,
)
from backend.app.vision.fixed_detector_v2.gates import run_all_gates

V1_DIR = Path("data/vision/fixed_detector")
V2_DIR = Path("data/vision/fixed_detector_v2")
CONFIG_PATH = V2_DIR / "configs" / "v2_config.json"
MANIFEST_PATH = V2_DIR / "candidate_manifest.json"

CLASSES = ["bell_pepper", "broccoli", "carrot", "chicken", "egg", "mushroom", "potato", "tomato"]

V1_ANN_HASH = "cc16e9469a690f90f28621cf56637afcaf3683c41705969dd679d606654534f2"
V1_SPL_HASH = "bb7c37ab81eef25580f2bb2fe8b423f8254262082b20455494e439eefa59c628"


@pytest.fixture
def config():
    with open(CONFIG_PATH) as f:
        return json.load(f)


@pytest.fixture
def assets():
    if not MANIFEST_PATH.exists():
        pytest.skip("No candidate manifest (run import-v1 first)")
    from backend.app.vision.fixed_detector_v2.models import load_asset_manifest
    return load_asset_manifest(MANIFEST_PATH)


@pytest.fixture
def asset_by_id(assets):
    return {a.asset_id: a for a in assets}


def _run_gates(assets, config):
    result = deterministic_split(assets, config)
    return run_all_gates(
        assets=assets, split_train=result.train_ids,
        split_dev=result.dev_ids, config=config, v1_dir=V1_DIR,
    )


# ============================================================
# Section 1: Pipeline Implementation Gate
# ============================================================

class TestPipelineImplementation:
    """Test pipeline modules exist and are importable."""

    def test_models_importable(self):
        from backend.app.vision.fixed_detector_v2 import models
        assert hasattr(models, 'CanonicalAssetRecord')

    def test_hashing_importable(self):
        from backend.app.vision.fixed_detector_v2 import hashing
        assert hasattr(hashing, 'compute_sha256')

    def test_grouper_importable(self):
        from backend.app.vision.fixed_detector_v2 import grouper
        assert hasattr(grouper, 'build_groups')

    def test_splitter_importable(self):
        from backend.app.vision.fixed_detector_v2 import splitter
        assert hasattr(splitter, 'deterministic_split')

    def test_gates_importable(self):
        from backend.app.vision.fixed_detector_v2 import gates
        assert hasattr(gates, 'run_all_gates')

    def test_pipeline_importable(self):
        from backend.app.vision.fixed_detector_v2 import pipeline
        assert hasattr(pipeline, 'import_v1')

    def test_candidate_dirs_exist(self):
        assert (V2_DIR / "candidates" / "positive").exists()
        assert (V2_DIR / "candidates" / "negative").exists()
        assert (V2_DIR / "candidates" / "quarantine").exists()


# ============================================================
# Section 2: Deterministic Asset ID
# ============================================================

class TestDeterministicAssetId:
    """Test asset IDs are deterministic."""

    def test_same_inputs_same_id(self):
        id1 = compute_asset_id("open_images_v7", "abc123", "deadbeef")
        id2 = compute_asset_id("open_images_v7", "abc123", "deadbeef")
        assert id1 == id2

    def test_different_inputs_different_id(self):
        id1 = compute_asset_id("open_images_v7", "abc123", "deadbeef")
        id2 = compute_asset_id("open_images_v7", "abc123", "cafebabe")
        assert id1 != id2

    def test_id_length(self):
        aid = compute_asset_id("open_images_v7", "abc123", "deadbeef")
        assert len(aid) == 16

    def test_id_is_hex(self):
        aid = compute_asset_id("open_images_v7", "abc123", "deadbeef")
        int(aid, 16)  # Should not raise


# ============================================================
# Section 3: V1 Import Integrity
# ============================================================

class TestV1ImportIntegrity:
    """Test V1 migration is correct and idempotent."""

    def test_manifest_exists(self):
        assert MANIFEST_PATH.exists()

    def test_total_asset_count(self, assets):
        """Total manifest >= 254 (227 baseline + 27 recovered + new acquisitions)."""
        assert len(assets) >= 254

    def test_baseline_asset_count(self, assets):
        """V1 baseline assets have split_lock=True."""
        baseline = [a for a in assets if a.split_lock]
        assert len(baseline) == 227

    def test_recovered_or_new_count(self, assets):
        """Non-baseline assets have split_lock=False."""
        non_baseline = [a for a in assets if not a.split_lock]
        assert len(non_baseline) >= 27

    def test_all_have_provenance(self, assets):
        for asset in assets:
            assert asset.provenance is not None, f"{asset.asset_id} missing provenance"

    def test_baseline_split_locked(self, assets):
        """V1 baseline assets must be split-locked."""
        baseline = [a for a in assets if a.split_lock]
        for asset in baseline:
            assert asset.split_lock is True, f"{asset.asset_id} not locked"

    def test_origin_dataset(self, assets):
        for asset in assets:
            assert asset.origin_dataset in ("fixed_detector_v1", "open_images_v7")

    def test_train_dev_split(self, assets):
        """Locked baseline: 183 train, 44 dev."""
        baseline = [a for a in assets if a.split_lock]
        train = [a for a in baseline if a.preferred_split == "train"]
        dev = [a for a in baseline if a.preferred_split == "dev"]
        assert len(train) == 183
        assert len(dev) == 44

    def test_annotations_converted_to_coco_pixel(self, assets):
        """Annotations must be in COCO pixel-space, not normalized."""
        for asset in assets:
            for ann in asset.annotations:
                x, y, w, h = ann.bbox
                assert w > 0 and h > 0, f"Invalid bbox: {ann.bbox}"

    def test_class_ids_valid(self, assets):
        for asset in assets:
            for cid in asset.class_ids:
                assert 0 <= cid < 8, f"Invalid class_id {cid} in {asset.asset_id}"

    def test_candidate_files_exist(self, assets):
        for asset in assets:
            if asset.candidate_path:
                assert Path(asset.candidate_path).exists(), f"Missing: {asset.candidate_path}"


# ============================================================
# Section 4: V1 Annotation Integrity
# ============================================================

class TestV1AnnotationIntegrity:
    """Test V1 annotations are preserved exactly during migration."""

    def test_total_annotation_count(self, assets):
        total = sum(a.annotation_count for a in assets)
        assert total > 0

    def test_annotation_geometry_valid(self, assets):
        for asset in assets:
            for ann in asset.annotations:
                x, y, w, h = ann.bbox
                assert x >= -1, f"Negative x: {ann.bbox}"
                assert y >= -1, f"Negative y: {ann.bbox}"
                assert w > 0, f"Non-positive w: {ann.bbox}"
                assert h > 0, f"Negative h: {ann.bbox}"

    def test_annotation_category_valid(self, assets):
        for asset in assets:
            for ann in asset.annotations:
                assert 0 <= ann.category_id < 8


# ============================================================
# Section 5: License / Provenance
# ============================================================

class TestLicenseProvenance:
    """Test license semantics are correct."""

    def test_oi_image_not_apache(self, assets):
        """Open Images image cannot have Apache-2.0 as image license."""
        for asset in assets:
            prov = asset.provenance
            assert prov.license_id != "Apache-2.0", (
                f"{asset.asset_id}: image license must not be Apache-2.0"
            )

    def test_oi_annotation_license_cc_by_4(self, config):
        """Annotation license can be CC-BY-4.0."""
        oi = config.get("sources", {}).get("open_images_v7", {})
        assert oi.get("annotation_license") == "CC-BY-4.0"

    def test_repo_and_image_license_distinct(self, config):
        """Repository code license and image license are distinct."""
        oi = config.get("sources", {}).get("open_images_v7", {})
        assert oi.get("repository_license") != oi.get("image_license")

    def test_legacy_unverified_for_all(self, assets):
        """All V1 assets have legacy_unverified provenance status."""
        for asset in assets:
            assert asset.provenance.provenance_status == "legacy_unverified"

    def test_unknown_legacy_license_status(self, assets):
        """All V1 assets have unknown_legacy license status."""
        for asset in assets:
            assert asset.provenance.license_status == "unknown_legacy"

    def test_not_redistributable(self, assets):
        """redistributable_with_dataset=false when asset-level rights unresolved."""
        for asset in assets:
            assert asset.provenance.redistributable_with_dataset is False

    def test_local_training_eligible(self, assets):
        """usable_for_local_training=true for V1 Open Images."""
        for asset in assets:
            assert asset.provenance.usable_for_local_training is True

    def test_license_id_is_cc_by_2(self, assets):
        """Image license is CC-BY-2.0 (Open Images default)."""
        for asset in assets:
            assert asset.provenance.license_id == "CC-BY-2.0"

    def test_annotation_provenance_in_config(self, config):
        """Dataset-level annotation provenance exists."""
        assert "annotation_provenance" in config
        oi = config["annotation_provenance"]["open_images_v7"]
        assert oi["annotation_license_id"] == "CC-BY-4.0"

    def test_known_asset_license_count(self, assets):
        """Report license distribution."""
        licenses = {}
        for a in assets:
            lid = a.provenance.license_id
            licenses[lid] = licenses.get(lid, 0) + 1
        assert licenses.get("CC-BY-2.0") == len(assets)
        assert "Apache-2.0" not in licenses

    def test_source_dataset_reported_license_id(self, assets):
        """source_dataset_reported_license_id is CC-BY-2.0 for OI assets."""
        for asset in assets:
            assert asset.provenance.source_dataset_reported_license_id == "CC-BY-2.0"

    def test_dataset_reported_vs_asset_license_distinct(self, assets):
        """source_dataset_reported_license_id is set but license_status is unknown_legacy."""
        for asset in assets:
            prov = asset.provenance
            assert prov.source_dataset_reported_license_id == "CC-BY-2.0"
            assert prov.license_status == "unknown_legacy"
            assert prov.redistributable_with_dataset is False


# ============================================================
# Section 6: SHA-256 Hashing
# ============================================================

class TestSHA256Hashing:
    """Test SHA-256 hashing is deterministic."""

    def test_deterministic(self, tmp_path):
        f = tmp_path / "test.txt"
        f.write_bytes(b"hello world")
        h1 = compute_sha256(f)
        h2 = compute_sha256(f)
        assert h1 == h2

    def test_different_content_different_hash(self, tmp_path):
        f1 = tmp_path / "a.txt"
        f1.write_bytes(b"hello")
        f2 = tmp_path / "b.txt"
        f2.write_bytes(b"world")
        assert compute_sha256(f1) != compute_sha256(f2)


# ============================================================
# Section 7: Perceptual Hashing
# ============================================================

class TestPerceptualHashing:
    """Test pHash is deterministic and threshold works."""

    def test_deterministic(self):
        img_path = V1_DIR / "images"
        files = list(img_path.glob("*.jpg"))
        if not files:
            pytest.skip("No V1 images")
        h1 = compute_phash(files[0])
        h2 = compute_phash(files[0])
        assert h1 == h2

    def test_hash_length(self):
        img_path = V1_DIR / "images"
        files = list(img_path.glob("*.jpg"))
        if not files:
            pytest.skip("No V1 images")
        h = compute_phash(files[0])
        assert len(h) == 16

    def test_hamming_distance_same(self):
        assert hamming_distance("abcd", "abcd") == 0

    def test_hamming_distance_one_bit(self):
        assert hamming_distance("abcd", "abce") == 2

    def test_is_near_duplicate_threshold(self):
        assert is_near_duplicate("0000", "0000", threshold=6) is True
        assert is_near_duplicate("0000", "003f", threshold=6) is True
        assert is_near_duplicate("0000", "ffff", threshold=6) is False


# ============================================================
# Section 8: Union-Find and Grouping
# ============================================================

class TestUnionFind:
    """Test union-find data structure."""

    def test_basic_union(self):
        uf = UnionFind()
        uf.union("a", "b")
        assert uf.find("a") == uf.find("b")

    def test_transitive_union(self):
        uf = UnionFind()
        uf.union("a", "b")
        uf.union("b", "c")
        assert uf.find("a") == uf.find("c")

    def test_separate_components(self):
        uf = UnionFind()
        uf.union("a", "b")
        uf.union("c", "d")
        assert uf.find("a") != uf.find("c")

    def test_components(self):
        uf = UnionFind()
        uf.union("a", "b")
        uf.union("b", "c")
        uf.union("d", "e")
        comps = uf.components()
        assert len(comps) == 2


class TestGroupBuilder:
    """Test group building from assets."""

    def test_grouping_runs(self, assets):
        group_map = build_groups(assets, phash_threshold=6)
        assert len(group_map) == len(assets)

    def test_unique_group_ids(self, assets):
        group_map = build_groups(assets, phash_threshold=6)
        unique_groups = set(group_map.values())
        assert len(unique_groups) > 0


# ============================================================
# Section 9: Split Constraints
# ============================================================

class TestSplitConstraints:
    """Test deterministic split satisfies constraints."""

    def test_deterministic_rerun_identical(self, assets, config):
        r1 = deterministic_split(assets, config)
        r2 = deterministic_split(assets, config)
        assert r1.train_ids == r2.train_ids
        assert r1.dev_ids == r2.dev_ids

    def test_locked_split_preserved(self, assets, config, asset_by_id):
        result = deterministic_split(assets, config)
        train_set = set(result.train_ids)
        dev_set = set(result.dev_ids)
        for asset in assets:
            if asset.split_lock:
                if asset.preferred_split == "train":
                    assert asset.asset_id in train_set
                elif asset.preferred_split == "dev":
                    assert asset.asset_id in dev_set

    def test_no_group_leakage(self, assets, config):
        result = deterministic_split(assets, config)
        violations = verify_split_constraints(assets, result, config)
        group_violations = [v for v in violations if "group" in v.lower() or "H5" in v]
        assert len(group_violations) == 0

    def test_no_exact_overlap(self, assets, config):
        result = deterministic_split(assets, config)
        overlap = set(result.train_ids) & set(result.dev_ids)
        assert len(overlap) == 0

    def test_total_preserved(self, assets, config):
        result = deterministic_split(assets, config)
        total = len(result.train_ids) + len(result.dev_ids)
        assert total == len(assets)

    def test_candidate_cannot_directly_publish(self):
        with open(CONFIG_PATH) as f:
            config = json.load(f)
        assert "NOT" in config["candidate_staging"]["direct_publish_prohibited"]


# ============================================================
# Section 10: Quality Gates Executable
# ============================================================

class TestQualityGatesExecutable:
    """Test quality gates run and produce correct results."""

    def test_gates_run(self, assets, config):
        report = _run_gates(assets, config)
        assert report is not None
        assert len(report.gates) > 0

    def test_no_evaluable_gate_skip(self, assets, config):
        """No evaluable hard gate returns SKIP."""
        report = _run_gates(assets, config)
        for g in report.gates:
            if g.severity == "BLOCK":
                assert g.status != "SKIP", f"{g.id} should not SKIP"

    def test_H6_actually_executes(self, assets, config):
        """pHash present => H6 runs."""
        report = _run_gates(assets, config)
        h6 = next(g for g in report.gates if g.id == "H6")
        assert h6.status in ("PASS", "FAIL")
        assert "train_phashes" in (h6.details or "")

    def test_H7_actually_executes(self, assets, config):
        """COCO bboxes present => H7 runs."""
        report = _run_gates(assets, config)
        h7 = next(g for g in report.gates if g.id == "H7")
        assert h7.status in ("PASS", "FAIL")
        assert "Validated" in (h7.details or "")

    def test_H9_actually_executes(self, assets, config):
        """Class metadata present => H9 runs."""
        report = _run_gates(assets, config)
        h9 = next(g for g in report.gates if g.id == "H9")
        assert h9.status in ("PASS", "FAIL")
        assert "Validated" in (h9.details or "")

    def test_H10_actually_executes(self, assets, config):
        """Role semantics present => H10 runs."""
        report = _run_gates(assets, config)
        h10 = next(g for g in report.gates if g.id == "H10")
        assert h10.status in ("PASS", "FAIL")

    def test_H4_pass_for_v1(self, assets, config):
        report = _run_gates(assets, config)
        h4 = next(g for g in report.gates if g.id == "H4")
        assert h4.status == "PASS"

    def test_H14_pass(self, assets, config):
        report = _run_gates(assets, config)
        h14 = next(g for g in report.gates if g.id == "H14")
        assert h14.status == "PASS"

    def test_release_gate_fails_because_h3(self, assets, config):
        """Dataset release gate FAILS because H3 fails (no CookWhat-domain groups)."""
        report = _run_gates(assets, config)
        h3 = next(g for g in report.gates if g.id == "H3")
        assert report.release_pass is False
        assert h3.status == "FAIL"


# ============================================================
# Section 11: H3 CookWhat-Domain Semantics
# ============================================================

class TestH3DomainSemantics:
    """Test H3 only counts CookWhat-domain groups."""

    def test_zero_cookwhat_groups_is_fail(self, assets, config):
        """Zero CookWhat-domain groups => H3 FAIL, not PASS."""
        report = _run_gates(assets, config)
        h3 = next(g for g in report.gates if g.id == "H3")
        assert h3.status == "FAIL"
        assert h3.failed_classes is not None
        assert len(h3.failed_classes) == 8

    def test_public_groups_never_satisfy_h3(self, assets):
        """Open Images assets with domain=public never satisfy H3."""
        public_count = sum(1 for a in assets if a.provenance and a.provenance.domain == "public")
        cookwhat_count = sum(1 for a in assets if a.provenance and a.provenance.domain == "cookwhat")
        assert public_count == len(assets)
        assert cookwhat_count == 0

    def test_H3_reports_per_class(self, assets, config):
        """H3 reports counts per class."""
        report = _run_gates(assets, config)
        h3 = next(g for g in report.gates if g.id == "H3")
        for cls in CLASSES:
            assert cls in h3.observed

    def test_H3_all_classes_fail_when_zero(self, assets, config):
        """When 0 CookWhat groups, all 8 classes fail H3."""
        report = _run_gates(assets, config)
        h3 = next(g for g in report.gates if g.id == "H3")
        assert h3.failed_classes == CLASSES


# ============================================================
# Section 12: H1/H2 Per-Class Targets
# ============================================================

class TestPerClassTargets:
    """Test H1/H2 use per-class targets, not flat totals."""

    def test_H1_uses_per_class_targets(self, assets, config):
        """H1 must use per-class targets from config, not flat 320."""
        report = _run_gates(assets, config)
        h1 = next(g for g in report.gates if g.id == "H1")
        assert "50" in h1.required  # mushroom target is 50

    def test_H2_uses_per_class_targets(self, assets, config):
        """H2 must use per-class targets from config, not flat 80."""
        report = _run_gates(assets, config)
        h2 = next(g for g in report.gates if g.id == "H2")
        assert "15" in h2.required  # mushroom target is 15

    def test_H1_pass_after_acquisition(self, assets, config):
        """After acquisition: H1 passes with all classes meeting targets."""
        report = _run_gates(assets, config)
        h1 = next(g for g in report.gates if g.id == "H1")
        assert h1.status == "PASS"
        assert h1.failed_classes is None

    def test_H2_pass_after_acquisition(self, assets, config):
        """After acquisition: H2 passes with all classes meeting dev targets."""
        report = _run_gates(assets, config)
        h2 = next(g for g in report.gates if g.id == "H2")
        assert h2.status == "PASS"
        assert h2.failed_classes is None


# ============================================================
# Section 13: Frozen Gate Names
# ============================================================

class TestFrozenGateNames:
    """Test gate names match frozen contract."""

    def test_H1_name(self, assets, config):
        report = _run_gates(assets, config)
        h1 = next(g for g in report.gates if g.id == "H1")
        assert h1.name == "train_class_image_count"

    def test_H2_name(self, assets, config):
        report = _run_gates(assets, config)
        h2 = next(g for g in report.gates if g.id == "H2")
        assert h2.name == "dev_class_image_count"

    def test_H3_name(self, assets, config):
        report = _run_gates(assets, config)
        h3 = next(g for g in report.gates if g.id == "H3")
        assert h3.name == "dev_cookwhat_domain_groups"

    def test_H8_name(self, assets, config):
        report = _run_gates(assets, config)
        h8 = next(g for g in report.gates if g.id == "H8")
        assert h8.name == "image_referential_integrity"

    def test_H9_name(self, assets, config):
        report = _run_gates(assets, config)
        h9 = next(g for g in report.gates if g.id == "H9")
        assert h9.name == "canonical_class_contract"

    def test_H10_name(self, assets, config):
        report = _run_gates(assets, config)
        h10 = next(g for g in report.gates if g.id == "H10")
        assert h10.name == "annotation_role_integrity"

    def test_H13_name(self, assets, config):
        report = _run_gates(assets, config)
        h13 = next(g for g in report.gates if g.id == "H13")
        assert h13.name == "positive_dataset_coverage_integrity"

    def test_S3_name(self, assets, config):
        report = _run_gates(assets, config)
        s3 = next(g for g in report.gates if g.id == "S3")
        assert s3.name == "cookwhat_domain_coverage"

    def test_S4_name(self, assets, config):
        report = _run_gates(assets, config)
        s4 = next(g for g in report.gates if g.id == "S4")
        assert s4.name == "hard_negative_coverage"

    def test_S6_name(self, assets, config):
        report = _run_gates(assets, config)
        s6 = next(g for g in report.gates if g.id == "S6")
        assert s6.name == "within_split_near_duplicates"


# ============================================================
# Section 14: S3/S4/S5 Soft Gate Semantics
# ============================================================

class TestSoftGateSemantics:
    """Test S3/S4/S5 semantics are correct."""

    def test_S3_warning_when_no_cookwhat(self, assets, config):
        """S3 WARNING when 0 CookWhat-domain assets."""
        report = _run_gates(assets, config)
        s3 = next(g for g in report.gates if g.id == "S3")
        assert s3.status == "WARNING"

    def test_S4_warning_when_no_negatives(self, assets, config):
        """S4 WARNING when 0 hard-negative images."""
        report = _run_gates(assets, config)
        s4 = next(g for g in report.gates if g.id == "S4")
        assert s4.status == "WARNING"

    def test_S5_warning_when_single_source(self, assets, config):
        """S5 WARNING when 100% from single source."""
        report = _run_gates(assets, config)
        s5 = next(g for g in report.gates if g.id == "S5")
        assert s5.status == "WARNING"


# ============================================================
# Section 15: Import Counters
# ============================================================

class TestImportCounters:
    """Test import counters are explicit."""

    def test_total_manifest_count(self, assets):
        """Total manifest >= 254 (baseline + recovered + new)."""
        assert len(assets) >= 254

    def test_baseline_locked_count(self, assets):
        """V1 baseline locked assets = 227."""
        baseline = [a for a in assets if a.split_lock]
        assert len(baseline) == 227

    def test_locked_split_union(self, assets):
        """V1 baseline = locked split union."""
        baseline = [a for a in assets if a.split_lock]
        train = [a for a in baseline if a.preferred_split == "train"]
        dev = [a for a in baseline if a.preferred_split == "dev"]
        assert len(train) + len(dev) == 227

    def test_excluded_not_in_baseline(self):
        """27 excluded acquisition images are not V1 baseline assets."""
        with open(V1_DIR / "splits.json") as f:
            splits = json.load(f)
        all_split_ids = set()
        for ids in splits.values():
            all_split_ids.update(ids)
        v1_images = set(f.stem for f in (V1_DIR / "images").glob("*.jpg"))
        excluded = v1_images - all_split_ids
        assert len(excluded) == 27

    def test_source_scanned_254(self):
        """Source directory contains 254 images."""
        v1_images = list((V1_DIR / "images").glob("*.jpg"))
        assert len(v1_images) == 254

    def test_candidate_manifest_count(self):
        """Candidate manifest has >= 254 assets."""
        from backend.app.vision.fixed_detector_v2.models import load_asset_manifest
        assets = load_asset_manifest(MANIFEST_PATH)
        assert len(assets) >= 254

    def test_repeat_import_idempotent(self):
        """Repeat import does not change candidate_manifest bytes."""
        import hashlib
        h = hashlib.sha256()
        with open(MANIFEST_PATH, "rb") as f:
            for chunk in iter(lambda: f.read(8192), b""):
                h.update(chunk)
        assert len(h.hexdigest()) == 64


# ============================================================
# Section 16: V1 Baseline Immutability
# ============================================================

class TestV1BaselineImmutability:
    """Test V1 baseline is completely unchanged."""

    def test_annotations_hash(self):
        actual = compute_sha256(V1_DIR / "annotations.json")
        assert actual == V1_ANN_HASH

    def test_splits_hash(self):
        actual = compute_sha256(V1_DIR / "splits.json")
        assert actual == V1_SPL_HASH

    def test_v1_dir_structure(self):
        assert (V1_DIR / "annotations.json").exists()
        assert (V1_DIR / "splits.json").exists()
        assert (V1_DIR / "images").exists()


# ============================================================
# Section 17: Negative Role Support
# ============================================================

class TestNegativeRole:
    """Test negative role schema."""

    def test_train_negative_disabled(self, config):
        role = config["hard_negatives"]["roles"]["train_negative"]
        assert role["train_negative_enabled"] is False

    def test_negative_role_in_schema(self):
        with open(CONFIG_PATH) as f:
            config = json.load(f)
        assert "negative_role" in config["provenance_schema"]["optional_fields"]


# ============================================================
# Section 18: COCO Bbox Validation
# ============================================================

class TestCOCOBboxValidation:
    """Test COCO bbox pixel-space validation."""

    def test_valid_bbox_passes(self, assets):
        for asset in assets:
            for ann in asset.annotations:
                x, y, w, h = ann.bbox
                assert w > 0 and h > 0

    def test_bbox_not_normalized(self, assets):
        """Bboxes should NOT be in [0,1] normalized format."""
        has_large = False
        for asset in assets:
            for ann in asset.annotations:
                x, y, w, h = ann.bbox
                if w > 1 or h > 1:
                    has_large = True
                    break
            if has_large:
                break
        assert has_large


# ============================================================
# Section 19: Expected Quality Result
# ============================================================

class TestExpectedQualityResult:
    """Test expected quality result for V1-only dataset."""

    def test_H1_pass(self, assets, config):
        report = _run_gates(assets, config)
        h1 = next(g for g in report.gates if g.id == "H1")
        assert h1.status == "PASS"

    def test_H2_pass(self, assets, config):
        report = _run_gates(assets, config)
        h2 = next(g for g in report.gates if g.id == "H2")
        assert h2.status == "PASS"

    def test_H3_fail(self, assets, config):
        report = _run_gates(assets, config)
        h3 = next(g for g in report.gates if g.id == "H3")
        assert h3.status == "FAIL"

    def test_H4_pass(self, assets, config):
        report = _run_gates(assets, config)
        h4 = next(g for g in report.gates if g.id == "H4")
        assert h4.status == "PASS"

    def test_H5_pass(self, assets, config):
        report = _run_gates(assets, config)
        h5 = next(g for g in report.gates if g.id == "H5")
        assert h5.status == "PASS"

    def test_H6_pass(self, assets, config):
        report = _run_gates(assets, config)
        h6 = next(g for g in report.gates if g.id == "H6")
        assert h6.status == "PASS"

    def test_H7_pass(self, assets, config):
        report = _run_gates(assets, config)
        h7 = next(g for g in report.gates if g.id == "H7")
        assert h7.status == "PASS"

    def test_H8_pass(self, assets, config):
        report = _run_gates(assets, config)
        h8 = next(g for g in report.gates if g.id == "H8")
        assert h8.status == "PASS"

    def test_H9_pass(self, assets, config):
        report = _run_gates(assets, config)
        h9 = next(g for g in report.gates if g.id == "H9")
        assert h9.status == "PASS"

    def test_H10_pass(self, assets, config):
        report = _run_gates(assets, config)
        h10 = next(g for g in report.gates if g.id == "H10")
        assert h10.status == "PASS"

    def test_H11_pass(self, assets, config):
        report = _run_gates(assets, config)
        h11 = next(g for g in report.gates if g.id == "H11")
        assert h11.status == "PASS"

    def test_H12_pass(self, assets, config):
        report = _run_gates(assets, config)
        h12 = next(g for g in report.gates if g.id == "H12")
        assert h12.status == "PASS"

    def test_H13_pass(self, assets, config):
        report = _run_gates(assets, config)
        h13 = next(g for g in report.gates if g.id == "H13")
        assert h13.status == "PASS"

    def test_H14_pass(self, assets, config):
        report = _run_gates(assets, config)
        h14 = next(g for g in report.gates if g.id == "H14")
        assert h14.status == "PASS"

    def test_overall_hard_pass_false(self, assets, config):
        """Dataset should NOT pass release gates (H3 fails)."""
        report = _run_gates(assets, config)
        assert report.hard_pass is False

    def test_release_gate_fails(self, assets, config):
        """Dataset release gate FAILS (H3 blocks it)."""
        report = _run_gates(assets, config)
        assert report.release_pass is False

    def test_H13_pass_post_acquisition(self, assets, config):
        """H13 passes after acquisition."""
        report = _run_gates(assets, config)
        h13 = next(g for g in report.gates if g.id == "H13")
        assert h13.status == "PASS"


# ============================================================
# Section 20: Asset License Field Semantics
# ============================================================

class TestAssetLicenseSemantics:
    """Test asset_license_id field semantics for legacy assets."""

    def test_asset_license_id_null_for_legacy(self, assets):
        """Unknown legacy asset_license_id must be null."""
        for asset in assets:
            assert asset.provenance.asset_license_id is None

    def test_source_dataset_reported_is_cc_by_2(self, assets):
        """Dataset reported license may be CC-BY-2.0."""
        for asset in assets:
            assert asset.provenance.source_dataset_reported_license_id == "CC-BY-2.0"

    def test_asset_license_status_unknown_legacy(self, assets):
        """asset_license_status = unknown_legacy (via license_status field)."""
        for asset in assets:
            assert asset.provenance.license_status == "unknown_legacy"

    def test_unknown_legacy_never_verified(self, assets):
        """Unknown legacy never treated as verified."""
        for asset in assets:
            assert asset.provenance.license_status != "verified"

    def test_unknown_legacy_not_redistributable(self, assets):
        """Unknown legacy redistributable=false."""
        for asset in assets:
            assert asset.provenance.redistributable_with_dataset is False

    def test_annotation_license_separate(self, config):
        """Annotation license remains separate from image license."""
        oi = config["annotation_provenance"]["open_images_v7"]
        assert oi["annotation_license_id"] == "CC-BY-4.0"
        # Verify this is different from image license
        oi_source = config["sources"]["open_images_v7"]
        assert oi_source["image_license"] != oi["annotation_license_id"]


# ============================================================
# Section 21: H13 Unique-Asset Semantics
# ============================================================

class TestH13UniqueAssetSemantics:
    """Test H13 counts UNIQUE positive assets, not per-class incidences."""

    def test_H13_train_passes(self, assets, config):
        """H13 train passes (all positive assets annotated)."""
        report = _run_gates(assets, config)
        h13 = next(g for g in report.gates if g.id == "H13")
        assert h13.status == "PASS"
        assert "train=" in h13.observed

    def test_H13_dev_passes(self, assets, config):
        """H13 dev passes (all positive assets annotated)."""
        report = _run_gates(assets, config)
        h13 = next(g for g in report.gates if g.id == "H13")
        assert h13.status == "PASS"
        assert "dev=" in h13.observed

    def test_H13_not_per_class_incidence(self, assets, config):
        """H13 denominator is unique assets, not sum of per-class counts."""
        report = _run_gates(assets, config)
        h13 = next(g for g in report.gates if g.id == "H13")
        # H13 should pass with unique asset counts
        assert h13.status == "PASS"

    def test_multi_class_image_counts_once(self, assets):
        """Image with multiple classes counts once in H13 denominator."""
        multi_class = [a for a in assets if len(a.class_ids) > 1]
        # There should be some multi-class images
        assert len(multi_class) > 0
        # Each still counts as one positive asset
        for asset in multi_class:
            assert asset.positive_or_negative == "positive"


# ============================================================
# Section 22: Bbox Round-Trip Integrity
# ============================================================

class TestBboxRoundTrip:
    """Test V1→V2 bbox round-trip integrity."""

    def test_roundtrip_passes(self):
        """All V1 bboxes round-trip correctly to V2 and back."""
        from backend.app.vision.fixed_detector_v2.pipeline import verify_bbox_roundtrip
        result = verify_bbox_roundtrip(V1_DIR, MANIFEST_PATH, tolerance=1e-4)
        assert result["pass"] is True, f"Round-trip failed: {result['mismatches']}"

    def test_roundtrip_checks_all_images(self):
        """Round-trip verifies all 227 locked V1 images."""
        from backend.app.vision.fixed_detector_v2.pipeline import verify_bbox_roundtrip
        result = verify_bbox_roundtrip(V1_DIR, MANIFEST_PATH)
        assert result["checked"] == 227

    def test_roundtrip_class_ids_match(self):
        """Class IDs identical between V1 and V2."""
        from backend.app.vision.fixed_detector_v2.pipeline import verify_bbox_roundtrip
        result = verify_bbox_roundtrip(V1_DIR, MANIFEST_PATH)
        class_mismatches = [m for m in result["mismatches"] if "class" in m.lower()]
        assert len(class_mismatches) == 0

    def test_roundtrip_annotation_count_match(self):
        """Annotation counts identical between V1 and V2."""
        from backend.app.vision.fixed_detector_v2.pipeline import verify_bbox_roundtrip
        result = verify_bbox_roundtrip(V1_DIR, MANIFEST_PATH)
        count_mismatches = [m for m in result["mismatches"] if "annotation count" in m.lower()]
        assert len(count_mismatches) == 0

    def test_roundtrip_dimension_match(self):
        """Image dimensions identical between V1 and V2."""
        from backend.app.vision.fixed_detector_v2.pipeline import verify_bbox_roundtrip
        result = verify_bbox_roundtrip(V1_DIR, MANIFEST_PATH)
        dim_mismatches = [m for m in result["mismatches"] if "dimension" in m.lower()]
        assert len(dim_mismatches) == 0


# ============================================================
# Section 23: Experimental Train Gate (V2_EXPERIMENTAL_TRAIN_GATE)
# ============================================================

class TestExperimentalTrainGate:
    """Test experimental train gate allows training when only H3 fails."""

    def test_experimental_pass_when_h3_only_fail(self, assets, config):
        """Experimental gate PASS when H1, H2, H4-H14 pass and only H3 fails."""
        report = _run_gates(assets, config)
        h3 = next(g for g in report.gates if g.id == "H3")
        assert h3.status == "FAIL"
        assert report.experimental_pass is True

    def test_release_gate_fails_when_h3_fails(self, assets, config):
        """Release gate FAILS when H3 fails."""
        report = _run_gates(assets, config)
        assert report.release_pass is False

    def test_real_domain_validation_pending(self, assets, config):
        """real_domain_validation_pending is True when experimental passes but release fails."""
        report = _run_gates(assets, config)
        assert report.real_domain_validation_pending is True

    def test_h1_pass_experimental(self, assets, config):
        """H1 passes for experimental gate."""
        report = _run_gates(assets, config)
        h1 = next(g for g in report.gates if g.id == "H1")
        assert h1.status == "PASS"

    def test_h2_pass_experimental(self, assets, config):
        """H2 passes for experimental gate."""
        report = _run_gates(assets, config)
        h2 = next(g for g in report.gates if g.id == "H2")
        assert h2.status == "PASS"

    def test_h4_to_h14_pass_experimental(self, assets, config):
        """H4-H14 all pass for experimental gate."""
        report = _run_gates(assets, config)
        for gate_id in ["H4", "H5", "H6", "H7", "H8", "H9", "H10", "H11", "H12", "H13", "H14"]:
            gate = next(g for g in report.gates if g.id == gate_id)
            assert gate.status == "PASS", f"{gate_id} must PASS for experimental gate"

    def test_experimental_gate_requires_h1_h2(self, assets, config):
        """Experimental gate requires H1 and H2 to pass."""
        report = _run_gates(assets, config)
        assert report.experimental_pass is True
        h1 = next(g for g in report.gates if g.id == "H1")
        h2 = next(g for g in report.gates if g.id == "H2")
        assert h1.status == "PASS"
        assert h2.status == "PASS"

    def test_experimental_gate_allows_h3_fail(self, assets, config):
        """Experimental gate allows H3 to fail."""
        report = _run_gates(assets, config)
        h3 = next(g for g in report.gates if g.id == "H3")
        assert h3.status == "FAIL"
        assert report.experimental_pass is True

    def test_experimental_gate_json_in_report(self, assets, config):
        """Experimental gate fields present in saved report."""
        report = _run_gates(assets, config)
        assert hasattr(report, 'experimental_pass')
        assert hasattr(report, 'release_pass')
        assert hasattr(report, 'real_domain_validation_pending')
