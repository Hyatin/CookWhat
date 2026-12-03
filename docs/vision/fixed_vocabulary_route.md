# Fixed-Vocabulary Detection Route Design

## Motivation

Open-vocabulary models (OWL-ViT, GroundingDINO) have fundamental limitations for CookWhat:

- OWL-ViT: 73% raw recall but poor score separability for 10/15 priority classes
- GroundingDINO: TBD (benchmarking in progress)
- Both are slow on Pi 5 CPU (10–20s per image)

A fixed-vocabulary detector trained specifically for CookWhat ingredients could achieve:
- Higher accuracy for covered classes
- Much faster inference (<3s on Pi 5)
- Better score separability (trained discriminative features)

## Target: 15-Class Pilot

### Priority Classes

From existing network benchmark DEV data:

| Class | Visual distinctiveness | OWL-ViT status |
|-------|----------------------|----------------|
| egg | High (white oval) | Works (80% recall) |
| mushroom | High (cap/stem) | Works (62% recall) |
| bell_pepper | Medium (shape, varied colors) | Partial (71% raw) |
| tomato | Medium (round, red) | Partial (80% raw, low scores) |
| broccoli | Medium (tree-like green) | Weak (100% raw, very low scores) |
| eggplant | Medium (elongated purple) | Weak (40% raw) |
| chicken_breast | Low (white/pink meat) | Weak (100% raw, low scores) |
| carrot | Low (orange elongated) | Weak (80% raw, overlap) |
| onion | Low (round, varied) | Weak (78% raw, overlap) |
| potato | Low (brown round) | Weak (60% raw, overlap) |
| garlic | Low (small white bulb) | Weak (50% raw, overlap) |
| scallion | Low (green elongated) | Weak (33% raw) |
| tofu | Low (white block) | Weak (100% raw, severe overlap) |
| beef | Low (red meat) | Weak (80% raw, identical scores) |
| pork_belly | Low (layered meat) | Weak (50% raw) |

### Parent-Level Predictions

For visually similar groups, consider parent-level detection:
- `root_vegetable` → potato, carrot, onion, garlic (hard to distinguish)
- `raw_meat` → beef, pork_belly, chicken_breast (hard to distinguish)
- `leafy_green` → scallion, broccoli (green shapes)

## Candidate Model Families

### Option A: YOLOv8-nano/small (Ultralytics)

- **License:** AGPL-3.0 (copyleft)
- **Parameters:** ~3M (nano), ~11M (small)
- **Inference:** ~200ms (nano), ~500ms (small) on Pi 5 CPU with ONNX
- **Format:** PyTorch → ONNX → NCNN (Pi optimized)
- **Ecosystem:** Mature, well-documented, active development
- **Concern:** AGPL-3.0 requires source disclosure for network deployment

### Option B: YOLOv5-nano/small

- **License:** GPL-3.0 (copyleft)
- **Parameters:** ~2M (nano), ~7M (small)
- **Inference:** ~200ms (nano) on Pi 5 with ONNX
- **Format:** PyTorch → ONNX → NCNN
- **Ecosystem:** Mature, many tutorials for edge deployment
- **Concern:** GPL-3.0 copyleft

### Option C: Train from scratch (custom lightweight detector)

- **License:** Fully controlled (Apache-2.0 or MIT)
- **Architecture:** MobileNetV3 + SSD or EfficientDet-lite
- **Parameters:** ~3–5M
- **Inference:** ~300–500ms on Pi 5 with ONNX
- **Format:** PyTorch → ONNX
- **Concern:** More engineering effort, less community support

### Option D: TensorFlow Lite / MediaPipe

- **License:** Apache-2.0
- **Architecture:** SSD MobileNet v2
- **Parameters:** ~4M
- **Inference:** ~100–300ms on Pi 5 with TFLite
- **Format:** TFLite (native Pi support)
- **Concern:** TensorFlow ecosystem (vs PyTorch in CookWhat)

## Training Data Requirements

### Minimum Pilot (proof of concept)

- **Per class:** 50–100 annotated images
- **Total:** ~750–1,500 images for 15 classes
- **Split:** 70% train, 15% val, 15% test
- **Source:** Wikimedia Commons + Open Images (existing benchmark images NOT included)
- **Annotation:** Bounding boxes + class labels
- **Time to collect:** ~1–2 weeks (manual curation + annotation)

### Reasonable Pilot (usable prototype)

- **Per class:** 200–500 annotated images
- **Total:** ~3,000–7,500 images
- **Source:** Wikimedia Commons + Open Images + augmentation
- **Annotation:** Bounding boxes + class labels
- **Time to collect:** ~2–4 weeks

### Production-Quality Scale

- **Per class:** 1,000–5,000 annotated images
- **Total:** ~15,000–75,000 images
- **Source:** Multiple sources + augmentation + pseudo-labeling
- **Time to collect:** ~1–3 months

## GroundingDINO as Teacher

If GroundingDINO shows strong accuracy in M2.4 benchmark:

### Annotation Proposal Pipeline

```
Image
→ GroundingDINO detection (proposal)
→ Human/metadata verification
→ Verified annotation
→ Training dataset
```

**GroundingDINO is NOT ground truth authority.** Proposals must be verified before entering training data.

### Benefits

- Reduces manual annotation effort by ~50–70%
- Proposals include bounding boxes (not just labels)
- Can process large image batches offline

### Risks

- GroundingDINO errors become training data if not verified
- Model bias propagates to student
- Must maintain verification discipline

## Dataset Split Rules

### Source-Aware Split

- Same photographer/source series must NOT span train/val/test
- Prevents visual style leakage
- Similar to M2.2 benchmark split rules

### EVAL Images Protected

- Current NETWORK_EVAL_V1 (20 images) must NEVER enter training
- Current DEV (77 images) — if used for training, must document and establish new eval
- Future user phone images — NEVER for training

### Training/Eval Separation

```
Training set:  Wikimedia + Open Images (new downloads)
Val set:       Same sources, different series
Test set:      Same sources, different series + optionally existing DEV
```

## Pi 5 Deployment

### Target Runtime

```
Image → preprocess → ONNX inference → postprocess → results
```

### Model Format Priority

1. ONNX (cross-platform, good CPU performance)
2. NCNN (Pi-optimized, fastest)
3. TFLite (if using TensorFlow models)

### Performance Targets

| Metric | Target | Stretch |
|--------|--------|---------|
| End-to-end latency | ≤3s | ≤1s |
| Model size | ≤50MB | ≤20MB |
| RAM usage | ≤200MB | ≤100MB |
| Classes covered | 15 | 20+ |

### Preprocessing

- Resize to 416×416 or 320×320 (YOLO standard)
- Normalize to [0, 1]
- No EXIF stripping needed (already handled by VisionService)

## Expected Accuracy Targets

For 15-class pilot on network benchmark:

| Metric | Minimum | Target | Stretch |
|--------|---------|--------|---------|
| Per-class recall (majority) | >30% | >60% | >80% |
| Multi-food recall | >20% | >50% | >70% |
| CONFIDENT precision | >80% | >90% | >95% |
| Overall F1 | >0.30 | >0.50 | >0.70 |

## Decision Criteria

After fixed-vocabulary pilot:

1. If accuracy meets targets AND latency ≤3s → **production candidate**
2. If accuracy meets targets BUT latency 3–8s → **review** (might accept)
3. If accuracy fails OR latency >10s → **architecture change needed**

## Next Steps (NOT in M2.4)

1. M2.4 completes GroundingDINO comparative gate
2. If GroundingDINO is strong teacher → use for annotation proposals
3. Collect training data (Wikimedia + Open Images)
4. Train 15-class pilot
5. Benchmark on same framework
6. Compare with OWL-ViT and GroundingDINO baselines
