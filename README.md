# CookWhat

**Edge AI-powered ingredient recognition & recipe recommendation**

[Project showcase](https://hyatin.com/projects/cookwhat) · [Live demo](https://hyatin.com/cookwhat) · [简体中文](README.zh-CN.md) · [Architecture](docs/ARCHITECTURE.md) · [Model card](docs/MODEL_CARD.md)

CookWhat is a self-hosted cooking assistant on a Raspberry Pi 5. It combines 237-class ingredient recognition with a standardized ingredient ontology, 26,156 active recipe variants and kitchen-aware recommendations. Pick ingredients manually or review suggestions from a fridge photo; CookWhat separates recipes into **“Ready to cook”** and **“A few things missing”** and explains what still needs to be supplied.

I built CookWhat as an independent project covering data engineering, computer vision experiments, recommendation rules, web development, account integration and production deployment on Raspberry Pi. The recognition worker is a separate, resource-limited process; the web app, recipe catalogue and recommendation engine continue to work manually if vision is unavailable.

## 1.4.4 · Live and maintained · 1 January 2027

| Scope | What it measures |
| --- | --- |
| 26,156 | Active recipe variants out of 26,198 records. 42 remain quarantined. |
| 3,631 | Canonical ingredients with stable IDs across languages |
| 237 | Visual classes: 52 standard classes + 185 optional Beta classes |
| 3,579 (13.68%) | Active variants with titles, steps and ingredient lines in both Chinese and English |

The 1.4.4 content patch accepted 736 recipe translations. Of those, 730 became fully bilingual for the first time, raising full bilingual coverage from 2,849 (10.9%) in 1.4.3 to 3,579 of 26,156 active variants (13.68%, net +730). Six records retain blank source ingredient lines. Recipe descriptions now display in the selected language when available and fall back to another available language. Project status is **Maintenance Mode**: bulk translation, catalogue expansion and model training are paused; future work follows user needs, maintenance and reported fixes.

## Product screenshots · 1.4.4

The screenshots below show the running 1.4.4 interface (English and Chinese) with a local guest kitchen and the real recipe catalogue. The vision worker remains the 1.3.9 Beta model; recognition confirmation screens are labelled historical where used.

| English | 简体中文 |
| --- | --- |
| ![CookWhat 1.4.4 interface in English](docs/images/cookwhat-144-en.png) | ![CookWhat 1.4.4 界面（中文）](docs/images/cookwhat-144-zh.png) |

![Localized recipe detail in 1.4.4](docs/images/cookwhat-144-detail-zh.png)

## Technology stack

- **Backend / data:** Python 3.13 runtime, FastAPI, SQLAlchemy, SQLite recipe catalogue (read-only), separate SQLite user store
- **Vision:** ONNX Runtime CPU on Raspberry Pi 5, exported Google SigLIP 2 Base Patch16 224 (Apache-2.0), FP32; offline PyTorch research on Windows/WSL2 with an RTX 3070 Ti laptop GPU (8 GB VRAM)
- **Frontend:** vanilla JavaScript/CSS with Hyatin Design System v1.0.0, bilingual Chinese/English interface
- **Identity and email:** MainWeb identity bridge with Supabase Auth; Brevo SMTP Relay for verification and password-reset email
- **Operations:** systemd services, version-pinned release directories, hashed manifests, backup/restore and rollback procedures

## From a photo to a recipe

Suppose you select tomatoes and your kitchen includes eggs. Exclude eggs for this meal and a recipe requiring both leaves “Ready to cook” — even if a photo suggestion includes eggs, an exclusion takes priority.

```mermaid
flowchart TD
  A[Photo upload] --> B[Pi CPU · frozen SigLIP 2 · up to 23 views]
  B --> C[Review and correct suggestions]
  C --> D[Canonical ingredient IDs]
  E[Manual search] --> D
  D --> F[Deterministic rule engine]
  G[Kitchen settings and exclusions] --> F
  H[SQLite recipe catalogue · 26,156 active] --> F
  F --> I[Ready to cook or A few things missing]
```

- **Manual and visual input converge on IDs.** Chinese, English and Dutch search terms and photo candidates resolve to canonical ingredient IDs and stable recipe variant IDs.
- **Data engineering separates two datasets.** The recipe catalogue and the computer-vision corpus have different provenance and cleaning rules; 26,156 recipes are never presented as visual training samples.
- **Recommendation is deterministic, not LLM-generated.** The engine checks required roles, seasoning profile, equipment groups, directed substitutions and exclusions, computes missing food cost, then sorts before pagination. Unknown durations stay unknown and sort last.
- **Vision is optional.** Photos are uploaded over HTTPS to the self-hosted service, processed locally in an isolated worker, and never sent to a third-party inference API. Every candidate requires user confirmation.

## Data engineering

**A. Recipes and canonical ingredients.** The catalogue is built offline from heterogeneous sources. HowToCook has a pinned public manifest and importer in this repository (101 recipes in the first M1 baseline). Food.com was imported at scale and cross-checked against two frozen archives: 12,585 of 18,695 frozen records showed quantity/ingredient array differences, and 12,437 records remain flagged for review rather than guessed. Xiachufang and RecipeNLG appear in the translation tooling as later source families; their full private adapters are not in the public snapshot. V3/V4 editorial recipes are recorded as a source in release scripts. All recipes share one 3,631-entity canonical ingredient ontology with multilingual names, aliases, roles (CORE / REQUIRED / SEASONING / OPTIONAL / GARNISH), unit normalisation, equipment groups and directed substitution pairs with explicit quality.

**B. Visual training and evaluation data.** Offline research acquired and reviewed images from Open Images, LVIS and targeted Wikimedia Commons queries, plus independently held-out kitchen scenes and an early Open Food Facts GTIN index (676,933 deduplicated codes). An early audit reconciled 8,502 images and 30,200 source boxes against FP32 teacher-review evidence; this is evidence coverage, not approved training labels. Exact SHA-256 deduplication, perceptual hashing and source-group isolation protect splits; partial labels are explicit rather than treating unmarked objects as negatives. A frozen 31-photo diagnostic set and larger held-out sets (151 → 544 → 808 → 8,570 photos across releases) are excluded from training. The released vocabulary is 237 classes (52 standard + 185 Beta); no full human-labelled gold corpus or production mAP/macro-F1 across all 237 classes is claimed.

See [Dataset engineering](docs/DATASET.md), [Training & experiments](docs/TRAINING.md), [Food.com cross-check](docs/FOODCOM-RC2.md) and [1.4.3 audit](docs/AUDIT-1.4.3.md).

## AI research and final vision model

The vision work asked how many useful ingredient suggestions could be recovered within a limited CPU, memory and latency budget on a Raspberry Pi 5.

| Route | Role in CookWhat | Observed result | Production? |
| --- | --- | --- | --- |
| Qwen3-VL / InternVL | Offline semantic review and auxiliary annotation | 8-image diagnostic: F1 54.5% / 57.1%; 31-photo set: F1 50–57%, multi-ingredient full hit 1/18, P50 3–25 s on RTX 3070 Ti | No — offline teacher only |
| Grounding DINO | Localization proposals for annotation | Pilot raw recall 33%, confident recall 0%, ~28 s median on Pi 5 | No — offline localization teacher |
| SAM 2.1 Tiny | Mask-quality evidence for review ordering | Used as review evidence, not ground truth | No — offline annotation assistant |
| D-FINE / RF-DETR | Specialist full-image detector training | 31-image Pi diagnostic: P95 1.57 s / 3.06 s; 7/18 truth items; false positives on all 12 OOV-only images; multi-ingredient full hits 0/18 | No — rejected |
| Frozen SigLIP 2 + specialist heads | Production visual features and class scoring | Single crop warm P95 ~0.65 s; consistent outputs across Pi CPU / Windows CPU / RTX CUDA in recorded tests | **Yes** |
| Multiscale overlapping crops | Production regional candidate strategy | 1.3.7 drawer example: 2/6 → 4/6 recalled, 14.8 s → 17.5 s | **Yes** |

The detector 0/18 metric is a strict all-target-in-one-photo hit rate on a small diagnostic set, not overall accuracy 0%.

**Final model.** The encoder is Google SigLIP 2 Base Patch16 224 (Apache-2.0), exported as ONNX and run in FP32. Inputs are RGB 224×224 with explicit horizontal-then-vertical BICUBIC resampling, scaled to [-1, 1] and L2-normalized to 768-dimensional embeddings. The backbone is frozen and was not trained from scratch. The standard tier covers 52 classes: 12 base classes combine zero-shot text cosine, a linear head and an MLP through calibrated relative-margin scoring with distractor rejection; additional standard classes use additive fitted prototype heads. The Beta tier is a 185 × 768 prototype matrix with per-class floors; each prototype is the normalized weighted mean of positive fitting embeddings, scored by dot product, with ranked thresholds, distractor margin, minimum similarity 0.77 and per-class view votes. 237 classes share one encoder; there are not 237 independent networks. Only the whole-image result is retained; regional views add candidates, and every candidate requires user confirmation.

Formula summary: `p_c = normalize(Σ w_i z_i / Σ w_i)`, `score_c(z) = z · p_c`, initial `floor_c = max(P25(positive calibration), max(explicit negatives) + 0.01)`. Full details are in [Model card](docs/MODEL_CARD.md) and [Training](docs/TRAINING.md).

## Edge deployment and performance scope

| Offline development | Online inference |
| --- | --- |
| Windows / WSL2, RTX 3070 Ti laptop GPU (8 GB VRAM) | Raspberry Pi 5, ARM64 CPU only |
| PyTorch feature extraction, prototype fitting, calibration | ONNX Runtime CPUExecutionProvider, FP32 encoder |
| Teacher-assisted annotation and data cleanup | Isolated Vision Worker behind a local Unix socket |
| Offline recipe ingestion and SQLite releases | FastAPI + read-only recipe SQLite + separate user SQLite |

The production region policy is `detail_grid_interleaved`: 1 whole image + 9 overlapping 3×3 grid views + 13 checkerboard detail views = up to 23 views per photo, inside an 18 s regional budget (1.1 s reserved for finishing) and a 22 s hard worker limit. A ready-made INT8 encoder graph could not be loaded by the Pi CPU provider, so production stays on verified FP32 rather than claiming an INT8 deployment.

| Version | Environment | Sample | Metric | Result | Scope |
| --- | --- | --- | --- | --- | --- |
| 1.3.9 | Isolated Pi acceptance | 17 photos | End-to-end P95; peak process memory | 16.21 s; ~1.07 GiB | Still-photo workflow; not 237-class accuracy |
| 1.3.9 | Public HTTPS acceptance | 17 photos | End-to-end P95 | 15.86 s | Includes network/queue; functional + latency check |
| 1.4.3 | Frozen Pi compatibility test (RC3) | 63 frozen photos with 10 labelled classes, 9 of them enabled | Candidate output match; P50 / P95; peak RSS | 63/63 matched · P50 15.699 → 15.525 s · P95 17.459 → 16.030 s · Peak RSS 907.7 → 925.7 MiB | Previous runtime → RC3. Measures inference latency and output consistency after the Pillow upgrade. Excludes public network time and does not establish accuracy across all 237 classes. |
| 1.2.1 | Historical recommendation benchmark | 39 labelled cases; 11,851 combos | Correctness; Pi request P95 | 39/39 hit; 91 ms serial / 470 ms at 4 concurrent | Recommendation engine, not image latency |

These are historical measured snapshots, not fresh benchmarks; public end-to-end time, worker P95, compatibility tests and recommendation latency are kept separate. See [Benchmarks](docs/BENCHMARKS.md) and [Vision RC3](docs/vision/RC3.md).

## How recommendation decides feasibility

The deterministic engine merges manual and confirmed photo ingredients into canonical IDs, applies exclusions/dietary links/unknown-composition filters, checks CORE and REQUIRED foods with exact → hierarchy → directed substitution priority, checks seasonings and equipment groups, computes missing food cost, and classifies a recipe as “Ready to cook” (no required food, seasoning or equipment missing and no substitution-quality issue), “A few things missing” (food cost ≤ 6 and no `CHANGES_RECIPE` substitution) or unavailable. Results sort deterministically before pagination; unknown durations sort last for ascending time. Examples validated against the live 1.4.4 API: tomato + egg + wok puts recipe 1 番茄炒蛋 in Ready to cook; removing the wok moves it to A few things missing; removing egg moves it to A few things missing with cost 5; excluding egg removes it from visible recommendations even though egg is selected.

## My contributions as an independent developer

- **Data:** integrated heterogeneous recipe sources; built canonical ingredient identities, aliases, roles, units, equipment, substitution and bilingual content structures; validated quality and release workflows.
- **ML / computer vision:** evaluated vision routes, prepared and audited datasets, explored assisted annotation, extracted cached SigLIP features, fitted scoring heads/prototypes, calibrated thresholds and tested real kitchen scenes before ARM CPU deployment.
- **Software:** implemented retrieval, kitchen-aware matching, recommendation rules, FastAPI endpoints, bilingual UI, account integration and persistent settings.
- **Deployment and maintenance:** self-hosted Pi deployment, isolated Vision Worker, resource limits, dependency locks, regression tests, backup restoration and rollback drills.

Third-party pretrained models, open-source software, external datasets and account services are clearly separated from my own work. The SigLIP 2 backbone was not trained from scratch, and no completed large-model distillation is claimed.

## Validation and engineering cases

- **Pillow resampling order (1.4.3):** Pillow 13.0.0 changed horizontal/vertical resampling order and altered one fridge photo's candidate set. Forcing horizontal-then-vertical BICUBIC restored 1,495/1,495 byte-identical views and 63/63 candidate outputs; this is compatibility, not accuracy.
- **Data repair and quarantine (1.4.3):** Of 51 unanchored recipes, 12 were corrected and 39 quarantined; 109 ingredient lines were restored across 106 recipes; 12,437 Food.com records remain flagged. EXCEPT checks confirmed recipe/ingredient/step IDs preserved.
- **Translation accounting (1.4.4):** 736 accepted translations added 730 fully bilingual variants; six records had empty source ingredient lines and stayed blank. Shape, numbers, units, completeness and no-fabrication checks gate publication; interrupted runs resume from checkpoints.
- **Regression maintenance:** 1.4.3 passed 149 business + 7 gateway tests (156) with 90.35% line coverage across measured core modules; 1.4.4 passed 80 candidate tests with 2 skipped. 1.4.4 keeps account, email and routing behavior unchanged.

## Known limitations and maintenance status

- Beta classes can produce false positives and missed detections; crowded drawers, occluded items and small targets still have recall gaps.
- Visually similar ingredients (salt/sugar, flours and starches, similar cuts, tofu/cheese, crab/shrimp) may return parent categories or parallel candidates.
- 237 classes is coverage, not accuracy; no aggregated mAP, macro-F1 or all-237-class recall is claimed. The 1.4.3 compatibility test covered only nine positive classes.
- Vision cannot verify allergens, spoilage, edibility, safe cooking temperatures or product composition. Check original recipes and packaging labels when exclusions matter.
- Some recipe sources can omit ingredients (12,437 Food.com records flagged); 42 records are quarantined. Fully bilingual coverage is 13.68%; six accepted 1.4.4 records keep blank ingredient lines.
- **Maintenance Mode:** version 1.4.4 stays online; bulk translation, catalogue expansion and model training are paused. Directions in [Roadmap](ROADMAP.md) are uncommitted research proposals.

## Running and reproducing

Start with the [test guide](docs/TESTING.md) and [deployment notes](docs/DEPLOYMENT.md). This public repository does not include production databases, model weights, full fixtures, images, credentials or private translation caches; reproducing the live service requires separately supplied, authorized assets and host configuration. Deployment scripts reference host-specific resources and must not be run blindly on a new machine. Public source access does not grant redistribution rights to third-party models, datasets or weights, and no blanket open-source or redistribution licence is asserted.

## Technical documentation

| Document | Scope |
| --- | --- |
| [Architecture](docs/ARCHITECTURE.md) | Data, recommendation, inference and deployment boundaries |
| [Dataset](docs/DATASET.md) | Provenance, ontology, annotation and leakage controls |
| [Training & experiments](docs/TRAINING.md) | Route comparison, teacher-assisted labels, prototype fitting and lessons learned |
| [Model card](docs/MODEL_CARD.md) | Intended use, limitations and inference behaviour |
| [Benchmarks](docs/BENCHMARKS.md) | Measured latency and evaluation scope |
| [Deployment & reproducibility](docs/DEPLOYMENT.md) | Historical quickstart, production deployment and archive boundaries |
| [Accounts & transactional email](docs/ACCOUNTS.md) | Shared identity, verification, reset and route compatibility |
| [Maintenance review](docs/MAINTENANCE_1_3_10.md) | 1.3.10 source/production boundary and acceptance evidence |
| [Privacy & security](SECURITY.md) | Data handling and responsible reporting |
| [Changelog](CHANGELOG.md) | Release milestones |
| [Roadmap](ROADMAP.md) | Future research, not shipped capabilities |
| [Historical M1 README](docs/M1-README.md) | Original quickstart and baseline documentation |
| [Source snapshot verification](docs/SOURCE_SNAPSHOT.md) | Source integration, static checks and focused synthetic tests |

**Creator and maintainer** · Hyatin (Weiyan Jiang)
