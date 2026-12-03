# M2.2 Network Benchmark

## Overview

This document describes the CookWhat Vision Network Benchmark — a real-world image dataset for evaluating OWL-ViT ingredient recognition on food photographs sourced from the internet.

## Sources

### Primary Source: Wikimedia Commons

All benchmark images are sourced from Wikimedia Commons with full provenance tracking:

- **License**: Each image carries its specific license (CC BY, CC BY-SA, CC0, GFDL, etc.)
- **Author**: Photographer/creator attribution where available
- **Source page**: Direct link to the Wikimedia Commons file page
- **SHA-256**: Cryptographic hash for integrity verification

No images are sourced from:
- Google Images / Bing Images / Baidu Images
- Pinterest / Xiaohongshu / Instagram
- Commercial recipe sites
- E-commerce sites

### License Policy

Every image must have an acceptable license for benchmark use:
- CC BY, CC BY-SA (all versions)
- CC0 / Public domain
- GFDL / GNU Free Documentation License
- Self-published / Own work licenses

Licenses are recorded per-image, not blanket-assumed. "Wikimedia = CC BY" is not acceptable — each file's specific license is verified from the API metadata.

## Dataset Composition

### Scene Types

| Type | Count | Description |
|------|-------|-------------|
| single | 85 | One benchmark ingredient |
| multi | 30 | Multiple ingredients in scene |
| negative | 18 | Kitchen items, no food ingredients |

### 15 Priority Ingredient Classes

| Class | DEV | HOLDOUT | Total |
|-------|-----|---------|-------|
| tomato | 5 | 1 | 6 |
| potato | 5 | 1 | 6 |
| onion | 5 | 1 | 6 |
| carrot | 4 | 1 | 5 |
| broccoli | 5 | 1 | 6 |
| eggplant | 5 | 1 | 6 |
| garlic | 2 | 1 | 3 |
| scallion | 3 | 1 | 4 |
| egg | 5 | 1 | 6 |
| chicken_breast | 2 | 1 | 3 |
| pork_belly | 2 | 1 | 3 |
| beef | 5 | 1 | 6 |
| tofu | 4 | 1 | 5 |
| bell_pepper | 5 | 1 | 6 |
| mushroom | 5 | 1 | 6 |

### DEV/HOLDOUT Split

- **DEV**: 77 VERIFIED images (used for prompt/threshold tuning)
- **NETWORK_HOLDOUT**: 20 VERIFIED images (frozen, no tuning)
- Split ratio: ~79/21 (target was ~70/30)
- Split is deterministic (random seed 42)
- Same ingredient images kept in same split (no leakage)

## Annotation Verification

### Verification Flow

```
search query / source label
  → candidate annotation
  → source metadata verification (Wikimedia title, categories, description)
  → VERIFIED annotation (if metadata confirms) or NEEDS_REVIEW (if uncertain)
  → benchmark (VERIFIED only)
```

### Verification Statuses

- **VERIFIED**: Annotation confirmed through source metadata or manual inspection. Used in benchmark.
- **NEEDS_REVIEW**: Cannot confirm from metadata alone. Excluded from benchmark.
- **REJECTED**: Confirmed to be incorrect (e.g., negative image actually contains food).

### Key Principles

1. **Search query ≠ ground truth**: The search query used to find an image is an ANNOTATION_HINT only.
2. **Ground truth authority**: annotations.json is the ONLY authoritative source. Filnames are human viewing aids.
3. **No filename inference**: `tomato_01.jpg` does NOT automatically have `tomato` as ground truth.
4. **No auto-annotation**: Annotations are verified through metadata or manual inspection, not auto-generated from search queries.

## DEV Baseline Results

### Configuration

- Model: google/owlvit-base-patch32 (revision cbc355fb364588351c5d51c7f74465e8e7ec6f72)
- Vocabulary: 105 vision-eligible ingredients, 292 prompts
- Thresholds: HIGH=0.70, LOW=0.35, GAP=0.10

### Before Prompt Tuning

| Metric | Value |
|--------|-------|
| Presence Precision | 0.0000 |
| Presence Recall | 0.0000 |
| Presence F1 | 0.0000 |
| Top-1 Accuracy | 0.0000 |
| Negative FP Rate | 0.0000 |

**Issue**: OWL-ViT with simple noun phrase prompts ("tomato", "egg") produces confidence scores well below the CONFIDENT threshold (0.70).

### After Prompt Tuning

**Change**: Added article-noun phrases to vocabulary prompts:
- Before: "tomato", "egg", "mushroom"
- After: "a tomato", "an egg", "a mushroom"

| Metric | Value |
|--------|-------|
| Presence Precision | 1.0000 |
| Presence Recall | 0.1486 |
| Presence F1 | 0.2588 |
| Top-1 Accuracy | 0.1774 |
| Negative FP Rate | 0.0000 |

### Per-Class Performance (DEV)

| Class | Support | Precision | Recall | F1 |
|-------|---------|-----------|--------|-----|
| egg | 5 | 1.00 | 0.80 | 0.89 |
| mushroom | 8 | 1.00 | 0.62 | 0.77 |
| tomato | 5 | 1.00 | 0.20 | 0.33 |
| bell_pepper | 7 | 1.00 | 0.14 | 0.25 |
| beef | 5 | 0.00 | 0.00 | 0.00 |
| broccoli | 5 | 0.00 | 0.00 | 0.00 |
| carrot | 5 | 0.00 | 0.00 | 0.00 |
| chicken_breast | 2 | 0.00 | 0.00 | 0.00 |
| eggplant | 5 | 0.00 | 0.00 | 0.00 |
| garlic | 4 | 0.00 | 0.00 | 0.00 |
| onion | 9 | 0.00 | 0.00 | 0.00 |
| pork_belly | 2 | 0.00 | 0.00 | 0.00 |
| potato | 5 | 0.00 | 0.00 | 0.00 |
| scallion | 3 | 0.00 | 0.00 | 0.00 |
| tofu | 4 | 0.00 | 0.00 | 0.00 |

## Error Analysis

### Error Categories

- **MODEL_MISS** (57 images): Ground truth ingredient not detected at CONFIDENT level
- **MODEL_CONFUSION**: Some REVIEW-level wrong detections (e.g., "pumpkin" for onion)
- **BACKGROUND_FALSE_POSITIVE**: None at CONFIDENT level (0% negative FP rate)

### Meat Ingredient Issues

- **beef**: Model detects egg/chicken_breast instead of beef (visual confusion)
- **pork_belly**: Model detects bell_pepper/chicken_breast instead of pork_belly
- **chicken_breast**: Partially works — detects "chicken" at REVIEW level, "chicken_breast" at CONFIDENT for one image

### Visual Similarity Issues

- **onion/scallion**: Model confuses with other vegetables
- **potato/carrot**: Model fails to detect (visually similar to other round/elongated objects)
- **garlic**: Small, textured — hard for OWL-ViT to detect

## Frozen Config

```json
{
  "benchmark_config_id": "owlvit-network-v1-config-01",
  "model_id": "owlvit-base-patch32",
  "hf_revision": "cbc355fb364588351c5d51c7f74465e8e7ec6f72",
  "vocabulary_version": "2.0",
  "high_threshold": 0.70,
  "low_threshold": 0.35,
  "ambiguity_gap": 0.10
}
```

## Tuning Rules

1. **CONFIDENT precision priority**: No false positives acceptable at CONFIDENT level
2. **Prompts are per-class**: No per-image tuning allowed
3. **Thresholds are global**: No per-class threshold tuning
4. **DEV only**: All tuning happens on DEV split only
5. **HOLDOUT frozen**: HOLDOUT is never used for tuning

## Limitations

1. **Low recall**: OWL-ViT detects only 15% of ground truth ingredients at CONFIDENT level
2. **Ingredient coverage**: Works well for egg/mushroom, poorly for meat/root vegetables
3. **Zero-shot limitations**: OWL-ViT is a zero-shot model; performance varies significantly by visual complexity
4. **Prompt sensitivity**: Confidence scores are highly sensitive to prompt phrasing
5. **Single source**: All images from Wikimedia Commons (may not represent real user photos)

## Files

| File | Description |
|------|-------------|
| `manifest.json` | Image metadata with provenance and SHA-256 |
| `annotations.json` | Ground truth with verification status |
| `splits.json` | DEV/HOLDOUT split (VERIFIED images only) |
| `frozen_benchmark_config.json` | Frozen evaluation configuration |
| `results/dev_baseline_v2.json` | DEV baseline results |
| `results/holdout_frozen.json` | HOLDOUT results (frozen config) |
| `results/pi_performance.json` | Raspberry Pi 5 performance metrics |
| `images/` | Downloaded benchmark images (gitignored) |
