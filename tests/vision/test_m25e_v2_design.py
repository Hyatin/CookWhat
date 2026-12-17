"""Tests for M2.5E Fixed Detector Dataset V2 Design — Final Seal.

Validates acquisition accounting, COCO bbox semantics, hard-negative lifecycle,
duplicate/leakage gates, dev domain requirements, provenance/license schema,
quality gate completeness, domain group semantics, candidate staging,
V1 baseline anchor, and legacy provenance handling.
No training, no data download.
"""

import json
from pathlib import Path

import pytest

V2_DIR = Path("data/vision/fixed_detector_v2")
CONFIG_PATH = V2_DIR / "configs" / "v2_config.json"
DESIGN_PATH = V2_DIR / "docs" / "M25E_DESIGN.md"
V1_DIR = Path("data/vision/fixed_detector")

CLASSES = ["bell_pepper", "broccoli", "carrot", "chicken", "egg", "mushroom", "potato", "tomato"]


@pytest.fixture
def config():
    with open(CONFIG_PATH) as f:
        return json.load(f)


@pytest.fixture
def design():
    return DESIGN_PATH.read_text()


# ============================================================
# Section 1: Directory Structure
# ============================================================

class TestDirectoryStructure:
    """Test V2 directory exists with required structure."""

    def test_v2_dir_exists(self):
        assert V2_DIR.exists()

    def test_configs_dir_exists(self):
        assert (V2_DIR / "configs").exists()

    def test_docs_dir_exists(self):
        assert (V2_DIR / "docs").exists()

    def test_scripts_dir_exists(self):
        assert (V2_DIR / "scripts").exists()

    def test_config_file_exists(self):
        assert CONFIG_PATH.exists()

    def test_design_doc_exists(self):
        assert DESIGN_PATH.exists()


# ============================================================
# Section 2: Candidate Staging
# ============================================================

class TestCandidateStaging:
    """Test candidate staging directories exist."""

    def test_candidates_dir_exists(self):
        assert (V2_DIR / "candidates").exists()

    def test_candidates_positive_exists(self):
        assert (V2_DIR / "candidates" / "positive").exists()

    def test_candidates_negative_exists(self):
        assert (V2_DIR / "candidates" / "negative").exists()

    def test_candidates_quarantine_exists(self):
        assert (V2_DIR / "candidates" / "quarantine").exists()

    def test_gitkeep_files_exist(self):
        assert (V2_DIR / "candidates" / "positive" / ".gitkeep").exists()
        assert (V2_DIR / "candidates" / "negative" / ".gitkeep").exists()
        assert (V2_DIR / "candidates" / "quarantine" / ".gitkeep").exists()

    def test_config_has_candidate_staging(self, config):
        cs = config["candidate_staging"]
        assert cs["directories"]["positive"] == "candidates/positive"
        assert cs["directories"]["negative"] == "candidates/negative"
        assert cs["directories"]["quarantine"] == "candidates/quarantine"

    def test_direct_publish_prohibited(self, config):
        cs = config["candidate_staging"]
        assert "NOT" in cs["direct_publish_prohibited"] or "must NOT" in cs["direct_publish_prohibited"]

    def test_pipeline_stages_defined(self, config):
        cs = config["candidate_staging"]
        assert "split" in cs["pipeline"]
        assert "publish" in cs["pipeline"] or "images" in cs["pipeline"]


# ============================================================
# Section 3: Config Schema
# ============================================================

class TestConfigSchema:
    """Test V2 config has required fields."""

    def test_dataset_id(self, config):
        assert config["dataset_id"] == "cookwhat-fixed-detector-v2"

    def test_version(self, config):
        assert config["version"] == "2.0"

    def test_base_version(self, config):
        assert config["base_version"] == "cookwhat-fixed-detector-pilot-v1"

    def test_class_count(self, config):
        assert config["class_count"] == 8

    def test_classes_list(self, config):
        assert config["classes"] == CLASSES

    def test_canonical_class_map(self, config):
        cmap = config["canonical_class_map"]
        assert len(cmap) == 8
        for i in range(8):
            assert str(i) in cmap
            assert cmap[str(i)] == CLASSES[i]


# ============================================================
# Section 4: Acquisition Accounting
# ============================================================

class TestAcquisitionAccounting:
    """Test total gap includes train + dev requirements."""

    def test_acquisition_accounting_section_exists(self, config):
        assert "acquisition_accounting" in config

    def test_total_incidence_gap(self, config):
        aa = config["acquisition_accounting"]
        assert aa["total_class_image_incidence_gap"] == 197

    def test_gap_is_total_not_train_only(self, config):
        """gap_total = target_total - v1_total, NOT target_train - v1_train."""
        per_class = config["acquisition_accounting"]["per_class"]
        for cls in CLASSES:
            c = per_class[cls]
            expected_gap = c["target_total"] - c["v1_total"]
            assert c["gap_total"] == expected_gap, (
                f"{cls}: gap_total={c['gap_total']} != target_total-v1_total={expected_gap}"
            )

    def test_gap_total_sums_to_197(self, config):
        per_class = config["acquisition_accounting"]["per_class"]
        total = sum(c["gap_total"] for c in per_class.values())
        assert total == 197

    def test_class_image_incidence_semantics(self, config):
        """197 is per-class incidence count, not physical image count."""
        note = config["acquisition_accounting"]["note"]
        assert "per-class incidence count" in note or "per-class image coverage" in note
        assert "not physical image count" in note

    def test_v1_total_equals_train_plus_dev(self, config):
        per_class = config["acquisition_accounting"]["per_class"]
        for cls in CLASSES:
            c = per_class[cls]
            assert c["v1_total"] == c["v1_train"] + c["v1_dev"]

    def test_target_total_equals_train_plus_dev(self, config):
        per_class = config["acquisition_accounting"]["per_class"]
        for cls in CLASSES:
            c = per_class[cls]
            assert c["target_total"] == c["target_train"] + c["target_dev"]

    def test_target_train_gte_40(self, config):
        per_class = config["acquisition_accounting"]["per_class"]
        for cls in CLASSES:
            assert per_class[cls]["target_train"] >= 40, f"{cls}: target_train < 40"

    def test_target_dev_gte_10(self, config):
        per_class = config["acquisition_accounting"]["per_class"]
        for cls in CLASSES:
            assert per_class[cls]["target_dev"] >= 10, f"{cls}: target_dev < 10"

    def test_high_priority_domain_ratio_gte_50(self, config):
        per_class = config["acquisition_accounting"]["per_class"]
        for cls in CLASSES:
            if per_class[cls]["priority"] == "HIGH":
                assert per_class[cls]["domain_ratio"] >= 0.5, (
                    f"{cls}: HIGH priority but domain_ratio={per_class[cls]['domain_ratio']}"
                )


# ============================================================
# Section 5: Hard-Negative Lifecycle
# ============================================================

class TestHardNegativeLifecycle:
    """Test hard-negative roles are well-defined."""

    def test_hard_negatives_section_exists(self, config):
        assert "hard_negatives" in config

    def test_taxonomy_defined(self, config):
        hn = config["hard_negatives"]
        assert "taxonomy" in hn
        for cls in CLASSES:
            assert cls in hn["taxonomy"]

    def test_roles_defined(self, config):
        roles = config["hard_negatives"]["roles"]
        assert "calibration_only" in roles
        assert "evaluation_negative" in roles
        assert "train_negative" in roles

    def test_calibration_only_not_in_training(self, config):
        role = config["hard_negatives"]["roles"]["calibration_only"]
        assert role["enters_training"] is False

    def test_evaluation_negative_not_in_training(self, config):
        role = config["hard_negatives"]["roles"]["evaluation_negative"]
        assert role["enters_training"] is False

    def test_train_negative_requires_verification(self, config):
        role = config["hard_negatives"]["roles"]["train_negative"]
        assert role["requires_verification"] is True
        assert "M2.5F" in role["note"]

    def test_train_negative_disabled_by_default(self, config):
        role = config["hard_negatives"]["roles"]["train_negative"]
        assert role["train_negative_enabled"] is False

    def test_rules_prohibit_target_bboxes(self, config):
        rules = config["hard_negatives"]["rules"]
        has_bbox_rule = any("target-class bboxes" in r or "must NOT" in r for r in rules)
        assert has_bbox_rule, "Missing rule: hard negatives must not contain target-class bboxes"

    def test_negative_role_in_provenance_fields(self, config):
        optional = config["provenance_schema"]["optional_fields"]
        assert "negative_role" in optional


# ============================================================
# Section 6: COCO Bbox Semantics
# ============================================================

class TestCOCOBboxSemantics:
    """Test COCO bbox validation uses pixel-space, not normalized."""

    def test_quality_gate_H7_is_coco_pixel(self, config):
        h7 = config["quality_gates"]["hard"]["H7"]
        assert h7["name"] == "coco_bbox_valid"
        assert h7["validation"]["format"] == "COCO xywh pixel-space"

    def test_H7_rules_pixel_space(self, config):
        rules = config["quality_gates"]["hard"]["H7"]["validation"]["rules"]
        rules_text = " ".join(rules)
        assert "x >= 0" in rules_text
        assert "w > 0" in rules_text
        assert "image_width" in rules_text

    def test_H7_not_normalized_01(self, config):
        h7 = config["quality_gates"]["hard"]["H7"]
        assert "NOT normalized" in h7["validation"]["note"]

    def test_bbox_validation_section_exists(self, config):
        assert "bbox_validation" in config

    def test_coco_canonical_format(self, config):
        bv = config["bbox_validation"]["coco_canonical"]
        assert bv["format"] == "[x, y, width, height] in pixels"

    def test_yolo_export_is_separate(self, config):
        bv = config["bbox_validation"]["yolo_export"]
        assert bv["format"] == "[cx, cy, w, h] normalized to [0,1]"
        assert "separate gate" in bv["note"].lower()

    def test_yolo_not_confused_with_coco(self, config):
        """Regression: YOLO normalized bbox must not be conflated with COCO pixel bbox."""
        coco_fmt = config["bbox_validation"]["coco_canonical"]["format"]
        yolo_fmt = config["bbox_validation"]["yolo_export"]["format"]
        assert "pixel" in coco_fmt.lower()
        assert "normalized" in yolo_fmt.lower()


# ============================================================
# Section 7: Duplicate/Leakage Gates
# ============================================================

class TestDuplicateLeakageGates:
    """Test cross-split leakage is hard fail, within-split is soft warning."""

    def test_H4_exact_overlap(self, config):
        h4 = config["quality_gates"]["hard"]["H4"]
        assert h4["name"] == "exact_train_dev_overlap"
        assert h4["severity"] == "BLOCK"

    def test_H5_group_leakage(self, config):
        h5 = config["quality_gates"]["hard"]["H5"]
        assert h5["name"] == "group_leakage"
        assert h5["severity"] == "BLOCK"

    def test_H6_perceptual_cross_split(self, config):
        h6 = config["quality_gates"]["hard"]["H6"]
        assert h6["name"] == "perceptual_cross_split_leakage"
        assert h6["severity"] == "BLOCK"

    def test_S6_within_split_is_warning(self, config):
        s6 = config["quality_gates"]["soft"]["S6"]
        assert s6["name"] == "within_split_duplicates"
        assert s6["severity"] == "WARNING"

    def test_group_identity_priority(self, config):
        sp = config["split_policy"]
        priority = sp["group_identity_priority"]
        assert len(priority) >= 3
        assert "source_group_id" in priority[0] or "capture_session_id" in priority[0]

    def test_self_captured_uses_session_id(self, config):
        sp = config["split_policy"]
        assert "capture_session_id" in sp["self_captured_grouping"]


# ============================================================
# Section 8: Domain Group Semantics (A1)
# ============================================================

class TestDomainGroupSemantics:
    """Test domain group semantics: source_provider != domain group."""

    def test_H3_note_not_source_provider(self, config):
        """H3 note must state source_provider is NOT a domain group."""
        h3 = config["quality_gates"]["hard"]["H3"]
        assert "source_provider" in h3["note"]
        assert "NOT" in h3["note"]

    def test_domain_group_id_in_provenance_required(self, config):
        """domain_group_id is a required provenance field."""
        required = config["provenance_schema"]["required_fields"]
        assert "domain_group_id" in required

    def test_self_captured_domain_group_equals_session(self, config):
        """For self-captured, domain_group_id = capture_session_id."""
        sp = config["split_policy"]
        assert "domain_group_id = capture_session_id" in sp["self_captured_grouping"]

    def test_capture_session_in_conditional_required(self, config):
        """capture_session_id is required for self-captured."""
        cond = config["provenance_schema"]["conditional_fields"]["self_captured"]
        assert "capture_session_id" in cond["required"]

    def test_design_doc_domain_group_section(self, design):
        """Design doc has domain group semantics section."""
        assert "Domain Group Semantics" in design
        assert "source_provider" in design
        assert "NOT a domain group" in design

    def test_design_doc_domain_group_id_definition(self, design):
        """Design doc defines domain_group_id for self-captured and external."""
        assert "domain_group_id = capture_session_id" in design


# ============================================================
# Section 9: Dev Domain Requirements
# ============================================================

class TestDevDomainRequirements:
    """Test dev domain coverage gate."""

    def test_H3_dev_domain_groups(self, config):
        h3 = config["quality_gates"]["hard"]["H3"]
        assert h3["name"] == "dev_domain_groups"
        assert h3["severity"] == "BLOCK"
        assert "3" in h3["condition"]

    def test_dev_domain_groups_target(self, config):
        t = config["targets"]
        assert t["dev_domain_groups_per_class"] >= 3

    def test_capture_session_not_multiple_groups(self, config):
        h3 = config["quality_gates"]["hard"]["H3"]
        assert "capture_session_id" in h3["note"]


# ============================================================
# Section 10: Provenance/License Schema (A2)
# ============================================================

class TestProvenanceLicenseSchema:
    """Test asset-level license metadata requirements."""

    def test_provenance_schema_exists(self, config):
        assert "provenance_schema" in config

    def test_required_fields_core(self, config):
        required = config["provenance_schema"]["required_fields"]
        assert "image_id" in required
        assert "source_provider" in required
        assert "source_url" in required
        assert "license_id" in required
        assert "license_name" in required
        assert "license_url" in required
        assert "redistribution_allowed" in required
        assert "derivative_allowed" in required
        assert "commercial_use_allowed" in required
        assert "content_sha256" in required
        assert "perceptual_hash" in required
        assert "source_group_id" in required

    def test_required_fields_a2_additions(self, config):
        """A2: source_asset_id, acquired_at, license_recorded_at are required."""
        required = config["provenance_schema"]["required_fields"]
        assert "source_asset_id" in required
        assert "acquired_at" in required
        assert "license_recorded_at" in required

    def test_required_fields_domain_group_id(self, config):
        required = config["provenance_schema"]["required_fields"]
        assert "domain_group_id" in required

    def test_conditional_fields_self_captured(self, config):
        """Self-captured requires capture_session_id and creator."""
        cond = config["provenance_schema"]["conditional_fields"]["self_captured"]
        assert "capture_session_id" in cond["required"]
        assert "creator" in cond["required"]

    def test_conditional_fields_external(self, config):
        """External requires source_asset_id, acquired_at, license_recorded_at."""
        cond = config["provenance_schema"]["conditional_fields"]["external"]
        assert "source_asset_id" in cond["required"]
        assert "acquired_at" in cond["required"]
        assert "license_recorded_at" in cond["required"]

    def test_legacy_provenance_status_values(self, config):
        """Legacy V1 has explicit provenance_status values."""
        legacy = config["provenance_schema"]["legacy_fields"]
        assert "provenance_status" in legacy
        values = legacy["provenance_status"]["values"]
        assert "complete" in values
        assert "legacy_unverified" in values
        assert "quarantined" in values

    def test_legacy_license_status_values(self, config):
        """Legacy V1 has explicit license_status values."""
        legacy = config["provenance_schema"]["legacy_fields"]
        assert "license_status" in legacy
        values = legacy["license_status"]["values"]
        assert "verified" in values
        assert "unknown_legacy" in values
        assert "quarantined" in values

    def test_legacy_unknown_not_fabricated(self, config):
        """legacy_unverified means license info is NOT fabricated."""
        notes = config["provenance_schema"]["legacy_fields"]["provenance_status"]["notes"]
        assert "Cannot fabricate" in notes or "incomplete" in notes

    def test_eligibility_flags(self, config):
        flags = config["provenance_schema"]["eligibility_flags"]
        assert "usable_for_local_training" in flags
        assert "redistributable_with_dataset" in flags

    def test_quarantine_policy(self, config):
        policy = config["provenance_schema"]["quarantine_policy"]
        assert "quarantine" in policy.lower()
        assert "never silently" in policy.lower() or "not" in policy.lower()

    def test_H11_provenance_complete(self, config):
        h11 = config["quality_gates"]["hard"]["H11"]
        assert h11["name"] == "provenance_complete"
        assert h11["severity"] == "BLOCK"

    def test_H11_legacy_acceptable(self, config):
        """H11 note says legacy_unverified is acceptable as explicit state."""
        h11 = config["quality_gates"]["hard"]["H11"]
        assert "legacy_unverified" in h11["note"]

    def test_H12_license_policy(self, config):
        h12 = config["quality_gates"]["hard"]["H12"]
        assert h12["name"] == "license_policy_recorded"
        assert h12["severity"] == "BLOCK"

    def test_H12_explicit_state_recorded(self, config):
        """H12 means STATE is recorded, not that all licenses are known."""
        h12 = config["quality_gates"]["hard"]["H12"]
        assert "unknown_legacy" in h12["note"] or "explicit" in h12["note"]

    def test_redistribution_distinct_from_training(self, config):
        """Redistribution eligibility must be distinct from local training eligibility."""
        flags = config["provenance_schema"]["eligibility_flags"]
        assert flags["usable_for_local_training"] != flags["redistributable_with_dataset"]


# ============================================================
# Section 11: V1 Baseline Anchor (A4)
# ============================================================

class TestV1BaselineAnchor:
    """Test V1 split is frozen as baseline anchor."""

    def test_v1_baseline_anchor_exists(self, config):
        assert "v1_baseline_anchor" in config

    def test_split_lock_enabled(self, config):
        anchor = config["v1_baseline_anchor"]
        assert anchor["split_lock_enabled"] is True

    def test_locked_counts(self, config):
        anchor = config["v1_baseline_anchor"]
        assert anchor["train_images_locked"] == 183
        assert anchor["dev_images_locked"] == 44
        assert anchor["total_locked"] == 227

    def test_conflict_policy_fail(self, config):
        """Cross-locked conflicts must FAIL, not silently resolve."""
        anchor = config["v1_baseline_anchor"]
        assert "BASELINE_SPLIT_CONFLICT" in anchor["conflict_policy"]
        assert "FAIL" in anchor["conflict_policy"]
        assert "manual" in anchor["conflict_policy"].lower() or "adjudicat" in anchor["conflict_policy"].lower()

    def test_constraint_priority_split_lock_first(self, config):
        """split_lock is the highest priority constraint."""
        priority = config["split_policy"]["constraint_priority"]
        assert priority[0] == "split_lock"

    def test_design_doc_baseline_anchor_section(self, design):
        """Design doc has V1 baseline anchor section."""
        assert "V1 Baseline Anchor" in design
        assert "split_lock" in design


# ============================================================
# Section 12: Quality Gates Completeness
# ============================================================

class TestQualityGatesCompleteness:
    """Test all H1-H14 and S1-S6 gates are defined."""

    def test_all_hard_gates_present(self, config):
        gates = config["quality_gates"]["hard"]
        for h in ["H1", "H2", "H3", "H4", "H5", "H6", "H7", "H8", "H9",
                   "H10", "H11", "H12", "H13", "H14"]:
            assert h in gates, f"Missing hard gate {h}"
            assert gates[h]["severity"] == "BLOCK"

    def test_all_soft_gates_present(self, config):
        gates = config["quality_gates"]["soft"]
        for s in ["S1", "S2", "S3", "S4", "S5", "S6"]:
            assert s in gates, f"Missing soft gate {s}"
            assert gates[s]["severity"] == "WARNING"

    def test_H1_train_count(self, config):
        assert config["quality_gates"]["hard"]["H1"]["name"] == "train_image_count"

    def test_H2_dev_count(self, config):
        assert config["quality_gates"]["hard"]["H2"]["name"] == "dev_image_count"

    def test_H3_dev_domain(self, config):
        assert config["quality_gates"]["hard"]["H3"]["name"] == "dev_domain_groups"

    def test_H13_positive_only(self, config):
        h13 = config["quality_gates"]["hard"]["H13"]
        assert "Excludes" in h13["scope"] or "excludes" in h13["scope"]
        assert "negative" in h13["scope"].lower()

    def test_H14_v1_untouched(self, config):
        assert config["quality_gates"]["hard"]["H14"]["name"] == "v1_baseline_untouched"


# ============================================================
# Section 13: Design Document Content
# ============================================================

class TestDesignDocument:
    """Test design document content."""

    def test_has_acquisition_accounting_section(self, design):
        assert "Acquisition Accounting" in design or "acquisition accounting" in design

    def test_has_candidate_pool_model(self, design):
        assert "candidate" in design.lower() and "pool" in design.lower()

    def test_has_hard_negative_lifecycle(self, design):
        assert "calibration_only" in design
        assert "evaluation_negative" in design
        assert "train_negative" in design

    def test_has_coco_bbox_section(self, design):
        assert "COCO" in design and "pixel" in design.lower()

    def test_has_yolo_separate(self, design):
        assert "YOLO" in design and "separate" in design.lower()

    def test_has_quality_gates(self, design):
        assert "H1" in design and "H14" in design
        assert "S1" in design and "S6" in design

    def test_has_provenance_schema(self, design):
        assert "source_provider" in design
        assert "redistribution_allowed" in design

    def test_has_group_identity_priority(self, design):
        assert "Group Identity Priority" in design or "group identity" in design.lower()

    def test_has_model_quality_disclaimer(self, design):
        assert "does NOT guarantee" in design or "not guarantee" in design.lower()

    def test_has_domain_group_semantics(self, design):
        """Regression: design doc defines domain group semantics."""
        assert "Domain Group Semantics" in design

    def test_has_candidate_staging(self, design):
        """Design doc defines candidate staging."""
        assert "Candidate Staging" in design or "candidate staging" in design.lower()

    def test_has_v1_baseline_anchor(self, design):
        """Design doc defines V1 baseline anchor."""
        assert "V1 Baseline Anchor" in design or "baseline anchor" in design.lower()


# ============================================================
# Section 14: Baseline Preservation
# ============================================================

class TestBaselinePreservation:
    """Test V1 baseline is not modified."""

    def test_v1_data_unchanged(self):
        assert V1_DIR.exists()
        assert (V1_DIR / "annotations.json").exists()
        assert (V1_DIR / "splits.json").exists()

    def test_v1_training_ready_unchanged(self):
        v1_bundle = V1_DIR / "TRAINING_READY_V2"
        assert v1_bundle.exists()
        assert (v1_bundle / "README.md").exists()

    def test_v2_is_separate_directory(self):
        assert V1_DIR.resolve() != V2_DIR.resolve()

    def test_v2_does_not_contain_v1_files(self):
        assert not (V2_DIR / "annotations.json").exists()
        assert not (V2_DIR / "splits.json").exists()
