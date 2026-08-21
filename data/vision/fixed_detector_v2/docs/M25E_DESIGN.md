# M2.5E — Fixed Detector Dataset V2 Design

**Date**: 2026-08-21
**Status**: FINAL_SEAL
**Baseline**: M2.5D (183 train / 44 dev, mAP 13.36%, AP50 23.28%)

---

## 1. Problem Statement

Current V1 dataset has insufficient unique-scene coverage per class:

| Class | V1 Train | V1 Dev | V1 Total | Issue |
|-------|----------|--------|----------|-------|
| bell_pepper | 10 | 2 | 12 | CRITICAL: lowest coverage |
| broccoli | 14 | 4 | 18 | HIGH: <20 total |
| carrot | 13 | 3 | 16 | CRITICAL: <20 total |
| chicken | 22 | 5 | 27 | MEDIUM |
| egg | 31 | 8 | 39 | OK |
| mushroom | 46 | 12 | 58 | GOOD |
| potato | 16 | 4 | 20 | HIGH: <25 total |
| tomato | 38 | 9 | 47 | OK (biased toward small bbox) |

Root cause: V1 sourced exclusively from Open Images V7, limited ingredient diversity.

---

## 2. V2 Goals

### 2.1 Primary Goal

Increase unique-scene coverage to ≥52 class-image incidences per class (≥40 train, ≥10 dev),
with emphasis on CookWhat-domain scenes.

### 2.2 Non-Goals

- NOT maximizing total bbox count
- NOT training any model
- NOT modifying V1 data
- NOT using generative AI images as primary training data

### 2.3 Success Criteria

V2 dataset passes all quality gates (Section 8) and enables training.

---

## 3. Acquisition Accounting

### 3.1 Candidate Pool Model

V2 does NOT pre-split new data into "train acquisition" and "dev acquisition".

The acquisition pipeline is:

```
candidate acquisition pool
→ provenance/group/duplicate processing
→ group-aware split
→ final check train/dev minimum gates
```

### 3.2 Per-Class Incidence Targets

| Class | V1 Total | Target Total | Gap | Priority | Domain Ratio |
|-------|----------|-------------|-----|----------|-------------|
| bell_pepper | 12 | 52 | 40 | HIGH | ≥50% |
| broccoli | 18 | 52 | 34 | HIGH | ≥50% |
| carrot | 16 | 52 | 36 | HIGH | ≥50% |
| chicken | 27 | 52 | 25 | MEDIUM | ~50% |
| egg | 39 | 52 | 13 | LOW | domain diversity |
| mushroom | 58 | 65 | 7 | LOW | CookWhat-domain |
| potato | 20 | 52 | 32 | HIGH | ≥50% |
| tomato | 47 | 57 | 10 | LOW | hard/domain only |
| **Total** | **237** | **434** | **197** | | |

**197 is per-class image coverage incidences, NOT physical image count.**
Multi-ingredient images contribute multiple class-image incidences.

### 3.3 Candidate Pool Strategy

**HIGH priority** (bell_pepper, broccoli, carrot, potato):
- New coverage ≥50% CookWhat-domain
- Public sources: Open Images V7 additional, Flickr CC, Wikimedia, Pexels, Unsplash
- Domain: kitchen, countertop, fridge, chopping board, grocery bag

**MEDIUM** (chicken):
- ~50% CookWhat-domain
- Focus: varied cuts, packaging, cooked variants

**LOW** (egg, mushroom):
- Priority: domain diversity over quantity
- Egg: varied forms (white, brown, carton, fried)
- Mushroom: varied species (shiitake, oyster, enoki)

**tomato**:
- Do NOT increase unless for hard-case or domain coverage
- Cherry, green, sun-dried, on vine only

### 3.4 Target Semantics

- `target_train` and `target_dev` are **post-split hard gates**
- They cannot be relaxed if group-aware split reduces counts
- If a class falls below target after split, acquire more candidates and re-split

---

## 4. Hard-Negative Taxonomy

### 4.1 Per-Class Hard Negatives

| Class | Hard Negatives |
|-------|---------------|
| bell_pepper | tomato (red), apple (red), pomegranate |
| broccoli | cauliflower, broccoli rabe, romanesco |
| carrot | sweet potato, parsnip, orange (whole) |
| chicken | turkey, pork chop, tofu (white) |
| egg | golf ball, onion (white, peeled), mozzarella ball |
| mushroom | small stone, cookie, garlic bulb |
| potato | onion, turnip, daikon, ginger root |
| tomato | apple (red), peach, red pepper |

### 4.2 Negative Role Lifecycle

Each negative image has an explicit `negative_role`:

**calibration_only**:
- NOT in detector training split
- Used for confidence threshold tuning and false-positive analysis
- Enters calibration set only

**evaluation_negative**:
- In dedicated negative evaluation set
- Used to measure false positive rates
- NOT in training

**train_negative**:
- Only enabled after M2.5F verifies YOLOX/NanoDet loaders support COCO image-with-zero-annotations
- M2.5E designs schema only; NOT enabled until M2.5F verification
- `train_negative_enabled` flag must be explicitly true

### 4.3 Hard-Negative Rules

- Hard negatives must NOT contain target-class bboxes
- Each negative image contains ONLY the hard-negative object
- `negative_role` must be recorded in provenance
- M2.5E phase: only `calibration_only` and `evaluation_negative` are populated
- Total target: ~60 images (5–10 per negative type)

---

## 5. V2 Directory Structure

```
data/vision/fixed_detector_v2/
├── candidates/                    # Candidate staging area
│   ├── positive/                  # Ingested positive assets, not yet split
│   ├── negative/                  # Negative assets, not yet published
│   └── quarantine/                # Failed provenance/license/format/dedup
├── images/                        # Published images (deterministic build only)
│   ├── train/
│   ├── dev/
│   └── hard_negatives/
├── manifest.json
├── provenance.json
├── annotations/
│   ├── instances_train.json
│   ├── instances_dev.json
│   └── hard_negatives.json
├── splits/
│   ├── train_image_ids.json
│   ├── dev_image_ids.json
│   └── groups.json
├── quality/
│   ├── quality_report.json
│   ├── duplicate_report.json
│   └── balance_report.json
├── configs/
│   └── v2_config.json
├── scripts/
├── docs/
│   ├── M25E_DESIGN.md
│   └── ACQUISITION_LOG.md
```

### 5.1 Candidate Staging Semantics

- `candidates/positive/`: Ingested positive assets awaiting provenance/group/duplicate processing and split
- `candidates/negative/`: Negative assets awaiting role assignment and publishing
- `candidates/quarantine/`: Assets that failed provenance, license, format, or duplicate checks
- `images/train/` and `images/dev/`: Published images created ONLY by the deterministic V2 builder
- Acquisition tools must NEVER write directly to `images/train/` or `images/dev/`

---

## 6. Group-Aware Split Policy

### 6.1 Group Identity Priority

Groups are determined in this priority order:

1. **Explicit `source_group_id` or `capture_session_id`** (highest priority)
2. **Same original source asset** (crops, rotations, resizes)
3. **Derived versions** (crop/rotation/resized from same source)
4. **Perceptual near-duplicate** (pHash Hamming distance ≤ 6)

### 6.2 Domain Group Semantics

**`source_provider`** identifies the source (e.g., `self`, `open_images`, `flickr`, `wikimedia`).
It is NOT a domain group. All self-captured images sharing `source_provider = "self"` must NOT be merged into one domain group.

**`source_group_id`** is the atomic group for split policy (must not span train/dev).

**`capture_session_id`** is required for all self-captured images.
Same physical scene, same ingredient arrangement, same continuous capture session = same `capture_session_id`, regardless of:
- Camera used (phone, DSLR, different device)
- Time gap (even > 5 seconds)
- Minor angle changes

**`domain_group_id`** is used for H3 (dev CookWhat-domain group diversity):
- For self-captured: `domain_group_id = capture_session_id` (or 1:1 derived from it)
- For external/public: use collection/session/source_group info; for truly independent single images, derive from stable `source_asset_id`
- `source_provider = "self"` must NOT be used as a domain group ID

### 6.3 Split Constraint Priority

Hard constraints (cannot be violated):

1. **split_lock**: V1 images retain their original train/dev assignment
2. **group_atomicity**: No group spans train and dev
3. **no_exact_or_perceptual_leakage**: No exact/pHash duplicates cross splits
4. **train_coverage_per_class**: ≥ 40 unique train images per class
5. **dev_coverage_per_class**: ≥ 10 unique dev images per class
6. **dev_domain_groups_per_class**: ≥ 3 CookWhat-domain groups per class in dev

Soft targets (optimized after hard constraints):

7. Overall ~75/25 train/dev ratio
8. Class balance
9. Source balance
10. Domain balance

### 6.4 Split Algorithm

```
1. Assign group_id to every image using priority rules above
2. Build group → images mapping
3. For each class:
   a. Collect all groups containing this class
   b. Sort groups by size (descending)
   c. Assign groups to dev until dev target reached (~25%)
   d. Remaining groups → train
4. Verify: no group spans train AND dev
5. Verify: per-class dev ratio is 20–30%
```

### 6.5 V1 Baseline Anchor

V1 train (183 images) and V1 dev (44 images) are frozen for M2.5D baseline comparison.

- V1 train images: `preferred_split = train`, `split_lock = true`
- V1 dev images: `preferred_split = dev`, `split_lock = true`
- V1 locked images must NEVER be reassigned to satisfy 75/25 or coverage targets
- New acquisitions fill remaining gaps via group-aware allocator

### 6.6 Baseline Split Conflict Policy

If M2.5F audit discovers:
- V1 locked train ↔ V1 locked dev exact duplicate (content_sha256)
- V1 locked train ↔ V1 locked dev pHash near-duplicate
- V1 locked train ↔ V1 locked dev source_group_id leakage
- V1 locked train ↔ V1 locked dev capture_session_id leakage

Then: `BASELINE_SPLIT_CONFLICT = FAIL`

Output conflict list for manual adjudication. Do NOT silently move V1 images.

### 6.7 Leakage Rules

**HARD FAIL** (blocks training):
- Exact duplicate (content SHA-256) crosses train/dev
- Perceptual near-duplicate group crosses train/dev
- Same source_group_id / capture_session_id crosses train/dev

**SOFT WARNING**:
- Excessive near-duplicates inside the SAME split

---

## 7. COCO Bbox Validation

### 7.1 Canonical Format

COCO annotations use **pixel-space [x, y, width, height]**, NOT normalized [0,1].

Validation rules:
- x >= 0
- y >= 0
- w > 0
- h > 0
- x + w <= image_width + 1px tolerance
- y + h <= image_height + 1px tolerance

### 7.2 YOLO Export Validation (Separate Gate)

YOLO format uses **normalized [cx, cy, w, h]** in [0,1].

This is a separate export gate applied during TRAINING_READY bundle generation.
YOLO normalized bbox validation must NOT be confused with COCO canonical validation.

---

## 8. Quality Gates

### 8.1 Hard Gates (BLOCK training if FAIL)

| Gate | Condition |
|------|-----------|
| H1 | Each class has ≥40 unique train images (positive only) |
| H2 | Each class has ≥10 unique dev images (positive only) |
| H3 | Each class has ≥3 independent CookWhat-domain groups in dev |
| H4 | Exact train/dev overlap = 0 |
| H5 | Group leakage = 0 (no group spans train+dev) |
| H6 | Perceptual near-duplicate cross-split leakage = 0 |
| H7 | Invalid COCO bbox = 0 (pixel-space xywh validation) |
| H8 | Missing annotated images = 0 |
| H9 | All category IDs match canonical class map |
| H10 | Canonical class ordering/schema valid |
| H11 | Provenance entry exists for every image |
| H12 | License policy state exists for every image (verified, unknown_legacy, or quarantined) |
| H13 | Positive train/dev annotation coverage ≥80% (excludes negatives) |
| H14 | V1 baseline directory remains untouched |

### 8.2 Soft Gates (WARNING, do not block)

| Gate | Condition |
|------|-----------|
| S1 | Class balance max/min < 3 preferred |
| S2 | Object-size distribution warning |
| S3 | Overall CookWhat-domain coverage ≥30% |
| S4 | ≥50 hard-negative images preferred |
| S5 | No provider/source dominates excessively |
| S6 | Excessive within-split perceptual duplicates warning |

### 8.3 Model Quality Disclaimer

V2 target train=40/class is a first-stage data gate.
It does NOT guarantee AP50 > 50%.
Model quality must be determined by retraining and held-out dev evaluation.

---

## 9. Provenance and License Policy

### 9.1 Required Metadata Per Image

Every image must have a provenance entry with:

| Field | Description |
|-------|-------------|
| image_id | Unique image identifier |
| source_provider | e.g., open_images_v7, flickr_cc, self_captured |
| source_asset_id | Provider-specific asset ID (required for external; stable local ID for self-captured) |
| source_url | Direct image URL |
| source_page_url | Nullable. Page URL where image was found |
| author / creator | Nullable for external. Required for self-captured |
| acquired_at | ISO 8601 timestamp |
| license_id | License identifier (e.g., CC-BY-4.0) |
| license_name | Human-readable license name |
| license_url | License URL |
| license_recorded_at | When license was recorded |
| redistribution_allowed | Boolean |
| derivative_allowed | Boolean |
| commercial_use_allowed | Boolean |
| usable_for_local_training | Boolean. True if license permits local training use |
| redistributable_with_dataset | Boolean. True only if license permits redistribution |
| domain | "public" or "cookwhat" |
| source_group_id | Group identifier for split policy |
| capture_session_id | Required for self-captured. Nullable for external |
| domain_group_id | For self-captured: = capture_session_id. For external: derived from source_asset_id or collection |
| content_sha256 | SHA-256 of image file |
| perceptual_hash | pHash of image |
| negative_role | Nullable for positive images. calibration_only / evaluation_negative / train_negative |

### 9.2 Conditional Requirements

**Self-captured images**:
- `capture_session_id` required
- `creator` field must exist
- `domain_group_id = capture_session_id`
- `source_asset_id` = stable local asset ID

**External/public images**:
- `source_asset_id` required
- `acquired_at` required
- `license_recorded_at` required
- Per-asset license verification required (provider default is NOT sufficient)

### 9.3 Legacy V1 Assets

V1 assets may lack complete original license provenance. These must NOT be fabricated.

Allowed explicit states:
- `provenance_status = legacy_unverified`
- `license_status = unknown_legacy`
- `redistributable_with_dataset = false`

This satisfies H11/H12 because the STATE is explicitly recorded.
`legacy_unverified` assets can serve as baseline-local training data but cannot be included in redistributable dataset bundles.

### 9.4 New External Assets

New external assets with unknown license must be:
- `provenance_status = quarantined`
- Placed in `candidates/quarantine/`
- NEVER silently accepted into the usable candidate pool

### 9.5 Eligibility Flags

- `usable_for_local_training`: True if license permits local training use
- `redistributable_with_dataset`: True only if license explicitly permits redistribution

These are distinct: an image can be usable_for_local_training=true but redistributable_with_dataset=false.

### 9.6 Quarantine Policy

Images with unclear license must be quarantined. Never silently accepted.

### 9.7 Asset-Level License Verification

Provider name alone is NOT sufficient license evidence.
Each image must record its actual license, not just the provider's default.

For example: Flickr images may be CC-BY-2.0, CC-BY-SA-2.0, or All Rights Reserved.
Each must be verified and recorded individually.

---

## 10. Baseline Preservation

V1 data and M2.5D training results are preserved as baseline:

- V1 data: `data/vision/fixed_detector/` (unchanged)
- V1 training results: preserved on GPU WSL machine
- V2 quality reports include V1 stats for comparison

---

## 11. Hard Gate: Training Readiness

Training may begin ONLY when:

1. V2 `quality_report.json` exists
2. All 14 hard gates (H1–H14) report PASS
3. User explicitly confirms training may begin
4. YOLOX/NanoDet environment is set up (from M2.5C patch)

If any hard gate FAILS, training is BLOCKED.

---

## 12. Files Changed (M2.5E)

| File | Action | Description |
|------|--------|-------------|
| `data/vision/fixed_detector_v2/` | CREATE | V2 dataset directory |
| `data/vision/fixed_detector_v2/docs/M25E_DESIGN.md` | CREATE | This design document |
| `data/vision/fixed_detector_v2/configs/v2_config.json` | CREATE | V2 build configuration |
| `CLAUDE.md` | UPDATE | Add fixed-detector data engineering principles |
| `tests/vision/test_m25e_v2_design.py` | CREATE | Design validation tests |

---

## 13. Next Steps (M2.5F, NOT this phase)

1. Implement reusable V2 dataset pipeline
2. Migrate V1 assets into V2 candidate pool
3. Implement hashing + dedup
4. Implement group graph
5. Implement deterministic splitter
6. Implement quality gate engine
7. Run quality gates (expected FAIL: insufficient coverage)
8. Acquire new images to fill gaps
