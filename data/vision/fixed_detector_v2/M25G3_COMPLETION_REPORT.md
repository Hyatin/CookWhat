# M2.5G.3 Completion Report — Public Dataset Completion for Experimental Training

**Date:** 2026-09-15
**Branch:** m2-local-vision
**MODEL TRAINING PERFORMED:** NO
**V1 MODIFIED:** NO

---

## A. Additional Public Assets

| Metric | Count |
|--------|-------|
| Total manifest | 528 |
| Locked (V1 baseline) | 227 |
| Unlocked (new acquisitions) | 301 |

## B. Final Per-Class Train Counts

| Class | Count | Target | Status |
|-------|-------|--------|--------|
| bell_pepper | 74 | 40 | ✅ |
| broccoli | 47 | 40 | ✅ |
| carrot | 52 | 40 | ✅ |
| chicken | 54 | 40 | ✅ |
| egg | 42 | 40 | ✅ |
| mushroom | 52 | 50 | ✅ |
| potato | 82 | 40 | ✅ |
| tomato | 48 | 45 | ✅ |

## C. Final Per-Class Dev Counts

| Class | Count | Target | Status |
|-------|-------|--------|--------|
| bell_pepper | 16 | 12 | ✅ |
| broccoli | 12 | 12 | ✅ |
| carrot | 12 | 12 | ✅ |
| chicken | 12 | 12 | ✅ |
| egg | 12 | 12 | ✅ |
| mushroom | 15 | 15 | ✅ |
| potato | 12 | 12 | ✅ |
| tomato | 15 | 12 | ✅ |

## D. H1-H14 Hard Gates

| Gate | Status | Description |
|------|--------|-------------|
| H1 | ✅ PASS | train_class_image_count |
| H2 | ✅ PASS | dev_class_image_count |
| H3 | ❌ FAIL | dev_cookwhat_domain_groups (0/3 for all classes) |
| H4 | ✅ PASS | exact_train_dev_overlap |
| H5 | ✅ PASS | group_leakage |
| H6 | ✅ PASS | perceptual_cross_split_leakage |
| H7 | ✅ PASS | coco_bbox_valid |
| H8 | ✅ PASS | image_referential_integrity |
| H9 | ✅ PASS | canonical_class_contract |
| H10 | ✅ PASS | annotation_role_integrity |
| H11 | ✅ PASS | provenance_complete |
| H12 | ✅ PASS | license_policy_recorded |
| H13 | ✅ PASS | positive_dataset_coverage_integrity |
| H14 | ✅ PASS | v1_baseline_untouched |

## E. S1-S6 Soft Gates

| Gate | Status | Description |
|------|--------|-------------|
| S1 | ✅ PASS | class_balance (max/min ratio = 2.0) |
| S2 | ✅ PASS | object_size_distribution |
| S3 | ⚠️ WARNING | cookwhat_domain_coverage (0%) |
| S4 | ⚠️ WARNING | hard_negative_coverage (0) |
| S5 | ⚠️ WARNING | source_diversity (100% open_images_v7) |
| S6 | ✅ PASS | within_split_near_duplicates |

## F. Provenance Distribution

| Source | Count | Domain |
|--------|-------|--------|
| open_images_v7 | 528 | public |

All assets have `provenance_status=legacy_unverified`, `license_status=unknown_legacy`.

## G. Duplicate/Leakage Audit

- Exact duplicates: 0
- Largest group: 1 (no near-duplicates)
- Cross-split pHash leaks: 0

## H. Experimental Train Gate

**V2_EXPERIMENTAL_TRAIN_GATE: ✅ PASS**

| Requirement | Status |
|-------------|--------|
| H1 PASS | ✅ |
| H2 PASS | ✅ |
| H3 | ❌ FAIL (allowed) |
| H4-H14 PASS | ✅ |

**REAL_DOMAIN_VALIDATION_PENDING: true**

Experimental training is permitted. Real-world CookWhat validation is pending.

## I. Release Gate

**V2_DATASET_RELEASE_GATE: ❌ FAIL**

H3 (dev CookWhat domain groups) remains FAIL because no self-captured CookWhat-domain images exist. H3 contract is unchanged.

## J. Future Challenge-Set Plan

Self-capture requirement has been deferred from mandatory training acquisition to later real-domain challenge set.

**Recommended future challenge set:**
- 3 real CookWhat sessions
- ~3-5 photos/session
- ~9-15 physical images total
- Scenes: kitchen counter, refrigerator, chopping board/food preparation
- Try to cover all 8 classes across the 3 sessions

**Purpose:** Real-domain evaluation, false-positive analysis, domain-shift measurement. Only add to training if evaluation shows a need.

## K. Tests

```
141 passed in 33.95s
```

Includes new `TestExperimentalTrainGate` test class (10 tests).

## L. Git Status

- Modified files: `acquisition.py`, `gates.py`, `cli.py`, `pipeline.py`, `splitter.py`, `test_m25f_pipeline.py`, `acquisition_report.json`
- New files: `scripts/acquire_remaining_gaps.py`, `M25G3_COMPLETION_REPORT.md`
- Not committed (waiting for review)

---

## Changes Made

1. **Acquisition URL strategy**: Switched from GCS (403/404) to Flickr OriginalURL from FiftyOne cache. Added `_load_targeted_flickr_index` for memory-efficient URL loading.

2. **Acquisition priorities**: Updated `PER_CLASS_GOALS` to match remaining H1/H2 gaps. Priority order: potato → chicken → broccoli → egg → carrot → mushroom.

3. **Experimental train gate**: Added `run_experimental_train_gate()` function and `V2_EXPERIMENTAL_TRAIN_GATE` logic to `gates.py`. Updated `QualityReport` with `experimental_pass`, `release_pass`, `real_domain_validation_pending` fields.

4. **CLI report**: Updated to show both release and experimental gate results.

5. **Rate limiting**: Increased download delay to 2.0s to avoid Flickr throttling.
