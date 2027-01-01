# CookWhat

**What can I cook with what I already have?**

[Project showcase](https://hyatin.com/projects/cookwhat) · [Live demo](https://hyatin.com/cookwhat) · [简体中文](README.zh-CN.md) · [Architecture](docs/ARCHITECTURE.md) · [Model card](docs/MODEL_CARD.md)

I built CookWhat to answer that question even when a fridge photo misses an ingredient or a recipe calls for equipment I don’t own. Pick ingredients manually or review suggestions from a photo. CookWhat separates recipes you can make now from ones that need a few more items and shows what’s missing.

The web app, recipe database, recommendation engine and CPU vision worker run on a self-hosted Raspberry Pi 5. Guests can set seasonings and equipment, filter by cuisine, exclude ingredients and sort by match or time. Sign in to save a kitchen profile and favorites.

## 1.4.4 · Live and maintained · 1 January 2027

| Scope | What it measures |
| --- | --- |
| 26,156 | Active recipe variants out of 26,198 records. 42 remain quarantined. |
| 3,631 | Canonical ingredients with stable IDs across languages |
| 237 | Visual classes with Beta enabled by default. Switch it off to use 52 standard classes. |
| 3,579 (13.68%) | Active recipes with titles, steps and ingredient lines in both Chinese and English |

The patch added translations to 736 records. Of those, 730 became fully bilingual, bringing the count from 2,849 to 3,579. Six retained empty ingredient lines from the source. Descriptions appear in the selected language when available and fall back to another available language. Bulk translation, catalogue expansion and model training are paused.

## From a photo to a recipe

Suppose you select tomatoes and your saved kitchen includes eggs. Exclude eggs for this meal and a recipe requiring both should leave the ready-to-cook group. A photo suggestion alone cannot put eggs back on the list.

```mermaid
flowchart TD
  A[Photo upload] --> B[Pi CPU · frozen SigLIP 2 · up to 23 views]
  B --> C[Review and correct suggestions]
  C --> D[Canonical ingredient IDs]
  E[Manual search] --> D
  D --> F[Filter and rank recipes]
  G[Kitchen settings and exclusions] --> F
  H[SQLite recipe catalogue] --> F
  F --> I[Ready now or missing items]
```

- **Offline development.** I used an RTX 3070 Ti under WSL2 for feature extraction and fitting. I evaluated vision-language models and specialist detectors, then kept the image encoder frozen so new classes could reuse existing features.
- **Online inference.** ONNX Runtime encodes the whole image and overlapping crops on the Pi CPU. Standard classifiers and 185 Beta prototypes score shared 768-dimensional embeddings. Per-class thresholds filter suggestions. Users can remove, correct or add items before confirming.
- **Recommendation.** Chinese, English and Dutch search terms resolve to ingredient IDs. The engine considers required ingredients, seasonings, equipment and exclusions, then sorts before pagination. Unknown durations stay unknown.
- **Service boundaries.** Photos travel over HTTPS to the self-hosted service. Recognition uses no external AI inference API. Manual selection works without the vision worker. MainWeb integrates Supabase Auth for identity and Brevo for transactional email.

## What the tests establish

In the [1.3.9 public test](docs/BENCHMARKS.md), end-to-end P95 was **15.86 s** across 17 photos. A separate [1.4.3 compatibility test](docs/vision/RC3.md) matched the previous candidate outputs on 63/63 photos after a Pillow upgrade. Only nine enabled classes had positive labels. The test establishes consistency on those inputs. Accuracy across the full vocabulary remains unmeasured.

The 1.4.4 candidate passed 80 tests with two skipped. Source recipes can still omit ingredients. The [source review](docs/FOODCOM-RC2.md) flagged 12,437 records for further checks. Review the original instructions and labels when exclusions matter.

## Development milestones

| Version | What changed |
| --- | --- |
| 1.2.0 | 2,855 active recipes and 1,181 canonical ingredients |
| 1.3.0 → 1.3.7 | Visual vocabulary grew from 12 to 24, 44, 49 and 59 classes |
| 1.3.9 | 237 classes on the Pi, including 185 optional Beta classes |
| 1.3.10 | Shared sign-in and the canonical `/cookwhat` route |
| 1.4.1 | Public search and recommendations for 26,195 active records, guest kitchens and cuisine filters |
| 1.4.2 | Shared Hyatin design system |
| 1.4.3 | Repaired 12 recipes, quarantined 39 more and restored 109 ingredient lines across 106 recipes. Updated the vision runtime. |
| 1.4.4 | Localized descriptions and 730 additional fully bilingual recipes. Maintenance mode. |

[1.4.4 patch and rollback](docs/recovery/COOKWHAT_1_4_4_PATCH.md) · [1.4.3 engineering review](docs/ARCHITECTURE-RC2.md) · [Translation tools](scripts/i18n/README.md)

## Technical documentation

| Document | Scope |
| --- | --- |
| [Architecture](docs/ARCHITECTURE.md) | Data, recommendation, inference and deployment boundaries |
| [Dataset](docs/DATASET.md) | Provenance, ontology, annotation and leakage controls |
| [Training & experiments](docs/TRAINING.md) | Model selection, teacher-assisted labels, specialist heads and lessons learned |
| [Model card](docs/MODEL_CARD.md) | Intended use, limitations and inference behavior |
| [Benchmarks](docs/BENCHMARKS.md) | Measured latency and evaluation scope |
| [Deployment & reproducibility](docs/DEPLOYMENT.md) | Historical quickstart, production deployment and archive boundaries |
| [Accounts & transactional email](docs/ACCOUNTS.md) | Shared identity, verification, reset, quotas, SMTP and route compatibility |
| [Maintenance review](docs/MAINTENANCE_1_3_10.md) | 1.3.10 source/production boundary and acceptance evidence |
| [Privacy & security](SECURITY.md) | Data handling and responsible reporting |
| [Changelog](CHANGELOG.md) | Release milestones |
| [Roadmap](ROADMAP.md) | Future research, not shipped capabilities |
| [Historical M1 README](docs/M1-README.md) | Original quickstart and baseline documentation |
| [Source snapshot verification](docs/SOURCE_SNAPSHOT.md) | Source integration, static checks and focused synthetic tests |

## Running the project

Start with the [test guide](docs/TESTING.md) and [deployment notes](docs/DEPLOYMENT.md). Production reproduction requires separate data, images, model weights and host configuration. Public source access does not grant blanket redistribution rights to the code, datasets or weights.

**Creator and maintainer** · Hyatin (Weiyan Jiang)
