# CookWhat

**Edge AI-powered ingredient recognition & recipe recommendation**

[Project showcase](https://hyatin.com/projects/cookwhat) · [Live demo](https://hyatin.com/cookwhat) · [简体中文](README.zh-CN.md) · [Architecture](docs/ARCHITECTURE.md) · [Model card](docs/MODEL_CARD.md)

CookWhat answers a practical question: **What can I cook with the ingredients I already have?** It connects a bilingual recipe knowledge base and ingredient-aware recommendation engine to a self-hosted computer vision pipeline running on a Raspberry Pi 5 edge server.

Select ingredients manually, or upload a photograph, review the suggested ingredients, and discover recipes ranked by what you have, what is missing and what kitchen equipment is available.

## 1.4.4 · Maintenance mode · 1 January 2027

Of **26,156 active recipes**, **3,579 (13.68%)** now have a title, steps and ingredient descriptions in both Chinese and English. The patch adds translated content to 736 recipes. Of these, 730 meet the full coverage criteria for the first time, up from 2,849. Six have blank source ingredient lines, which remain blank.

Recipe details show localized introductions when available. The same recipe and ingredient IDs serve both languages. The catalogue retains 3,631 canonical ingredients and 237 visual classes. Full translation is on hold. Future fixes and translations will follow user needs.

[Patch notes and rollback](docs/recovery/COOKWHAT_1_4_4_PATCH.md) · [Roadmap](ROADMAP.md)

## 1.4.3 maintenance release — 27 December 2026

The maintainer confirmed the production cutover and real-account acceptance. The public health endpoint returned `{"status":"ok"}` and the public application loaded after cutover. The release integrates RC2 Web/catalogue fixes and the RC3 Vision dependency upgrade; the [release source](https://github.com/Hyatin/CookWhat/tree/release/1.4.3) is preserved at `03e57cc`.

- **26,156 active recipes**, 42 quarantined records (26,198 total), 3,631 canonical ingredients; all existing IDs retained. Of 51 records without required ingredient roles, 12 were corrected and 39 quarantined. Evidence-based recovery added 109 ingredient lines to 106 recipes; 12,437 source records remain flagged for review rather than guessed.
- Corrected guest kitchen/session behavior, recommendation pagination, account-state cleanup and concurrent kitchen writes. Batched detail queries, improved API contracts, tests, reproducible builds and rollback; retained Hyatin Design System v1.0.0.
- RC2: 149 business tests and 7 gateway tests passed; 90.35% line coverage for the measured Web/domain/auth/recommendation modules. Production database integrity and backup restoration were verified by the maintainer.
- Vision dependencies upgraded with an offline hashed lock (including Pillow 13.0.0). Explicit horizontal-then-vertical resampling preserved all 1,495 encoded views from 65 photos; paired candidate outputs matched on 63/63 frozen photos. All 237 classes, model weights and thresholds remain unchanged. Candidate P95 inference latency: 17.46 → 16.03 s on that frozen set; not a new public end-to-end benchmark.
- The frozen labels cover only nine positive classes among the 237 enabled classes; this is a compatibility regression, not a comprehensive accuracy evaluation. The dependency audit records one remaining medium-severity ImageMath advisory outside the current upload path.

See [final release and rollback](docs/FINAL-1.4.3.md), [RC2 evidence](docs/RELEASE-RC2.md), [Vision RC3 evidence](docs/vision/RC3.md) and [Food.com investigation](docs/FOODCOM-RC2.md). Candidate evidence is reported from the maintainer's Pi; the repository does not include production databases, weights or private test files.

## Phase II historical release snapshot — 19 December 2026

| Measure | Reported production result |
| --- | --- |
| Deployed application on 19 December | 1.4.1 (Phase II; 237 vision classes unchanged) |
| Recognition vocabulary | 237 active ingredient classes |
| Recognition tiers | 52 standard + 185 optional Beta (enabled by default) |
| Recipe catalogue | 26,195 active recipe records: 2,855 preserved + 23,340 added; publicly searchable and recommendable |
| Ingredient ontology | 3,631 canonical ingredients |
| Public photo processing | P95 15.86 s in the 1.3.9 17-photo browser acceptance run |
| Production backend / inference | Self-hosted Raspberry Pi 5, CPU-only inference |
| Development compute | RTX 3070 Ti laptop GPU (8 GB), Windows/WSL2 |
| Catalogue image coverage | 45.64% real photos; 100% including category illustrations |
| Bilingual recipe coverage | 10.90%; original-language fallback for the remaining recipes |
| Phase II acceptance | 48 initial regression tests; 8 hotfix tests; focused API and browser checks passed |
| Project phase | Phase II deployed; catalogue expansion paused |

The figures are reported by the 19 December 2026 Phase II release and successful local production health check; they have not been independently reproduced from this repository. Historical vision latency remains from the 1.3.9 acceptance run. The 1.4.1 hotfix on the same day removed the owner-only restriction on catalogue discovery and recommendations. Source URLs and permission status remain recorded; public catalogue availability does not establish redistribution permission. In particular, 237 is the number of active classes, **not an accuracy score**. Beta suggestions may contain false positives and omissions. Every candidate requires human confirmation.

> The 1.4.3 release source reconciles the Phase II Web implementation with the audited maintenance code. See [audit](docs/AUDIT-1.4.2.md), [testing](docs/TESTING.md) and [deployment](docs/DEPLOYMENT.md). Catalogs, photographs, credentials, worker weights and historical test assets are supplied separately.

## Phase II catalogue delivery — 19 December 2026

The 1.4.1 hotfix enables full-catalogue guest and signed-in recommendations, cuisine filters (including unclassified), match and cooking-time ordering before pagination, and persistent guest kitchen/seasoning settings that participate in ranking. Eight targeted regression tests and isolated Chromium desktop/mobile and ordinary-account checks passed; the production hotfix passed its health check. Guest recommendations and the new UI controls were also checked on the live site.

- Froze 23,343 ingredient-mapped candidates and imported 23,340 after deduplication, preserving all 2,855 original recipes, IDs, account data and 2,835 existing Qwen outputs.
- Expanded the ingredient ontology from 1,181 to 3,631 entities with stable identities and localized names; preserved all 237 vision classes.
- Added category illustrations for recipes without source photos, and retained source links when available. Unknown quantities, cooking times and cuisines are not invented.

## 1.3.10 maintenance release — 18 December 2026

The 1.3.10 release established [hyatin.com/cookwhat](https://hyatin.com/cookwhat). Legacy page URLs redirect to the canonical route; existing `/cook/api/v1/` and `/cook/static/` paths remain compatible.

- Site-wide account identity is provided by Supabase Auth through Mainweb. Registration requires email ownership verification; password recovery uses email codes.
- Hyatin-branded transactional email uses Brevo SMTP Relay with validated STARTTLS, persistent limits and a monthly systemd health check on the Pi. The application adds no tracking; Brevo may add anonymous provider-level tracking.
- Reported acceptance: 43/43 public account-flow checks with real email, DKIM and DMARC pass, 84 CookWhat regression tests passed. The owner confirmed delivery of the initial monthly health-check message and a read-only SQLite integrity check returned `ok` with no foreign-key violations.
- The 1.3.9 vision worker, model weights, recognition vocabulary, recipe catalogue and ranking logic remain unchanged. AI development remains paused.

See [account architecture and operations](docs/ACCOUNTS.md), [deployment](docs/DEPLOYMENT.md), [security](SECURITY.md) and [maintenance review](docs/MAINTENANCE_1_3_10.md) for boundaries, evidence and follow-up.

## Built for resource-constrained edge computing

Unlike applications that require a dedicated GPU inference server or cloud AI API for each prediction, CookWhat's production website, backend, database and vision worker are hosted on a Raspberry Pi 5. Production image inference uses ONNX Runtime on the Pi CPU; the Windows RTX 3070 Ti was used for offline development and fitting, not for online serving.

This hardware constraint shaped the system: a frozen shared SigLIP 2 encoder, lightweight incremental prototype scoring, bounded multiscale crops, asynchronous upload handling and isolated service operation. The goal is practical single-photo recognition and independent, low-cost hosting rather than real-time video inference. The public end-to-end single-photo P95 of **15.86 seconds** (17-photo acceptance batch; isolated P95 16.21 seconds) captures this trade-off, not a claim of superiority over a large server. Users can continue with manual ingredient selection if they prefer not to wait for vision.

Photos are uploaded over HTTPS to the self-hosted server; inference runs there, not on the visitor's phone or browser, and does not require sending images to an external AI inference API.

## Product features

- Ingredient-first recipe discovery, including missing main ingredients, seasonings and equipment.
- Chinese/English interface and ingredient search, Dutch ingredient search, and bilingual recipe content where available; untranslated recipes retain the source language.
- Photo-based suggestions with manual confirmation, correction, deletion and addition.
- Cuisine and cooking-time filters, favorites and persistent kitchen settings.
- User-controlled ingredient exclusions and explicit uncertainty around allergen evidence.
- Manual recommendation remains usable if vision is disabled.

## Architecture

```mermaid
flowchart TD
    A[User photo] --> B[Local image decoding and bounded crops]
    B --> C[Frozen SigLIP 2 encoder]
    C --> D[52 standard classes + 185 Beta prototypes]
    D --> E[Thresholds and candidate aggregation]
    E --> F[User confirmation and edits]
    G[Manual ingredient search] --> F
    F --> H[Canonical ingredient ontology]
    H --> I[Recipe retrieval and ranking]
    J[(Recipe catalogue)] --> I
    K[Kitchen equipment and preferences] --> I
    I --> L[Recipe detail and missing ingredients]
```

The deployed inference path does not require a cloud vision-language model per request. Offline training used pretrained visual features and specialist heads, supported by multiple teacher models and quality controls. In the uploaded source, incremental classes are fitted as normalized, weighted prototypes of 768-dimensional visual embeddings with class-specific calibrated similarity floors, rather than end-to-end retraining of the backbone. See [training](docs/TRAINING.md) for the actual implementation.

## Engineering contributions

- **System integration:** ingredient ontology, bilingual catalogue, deterministic retrieval/ranking, authentication and responsive web interaction.
- **Experimental model selection:** evaluated VLM teachers and specialist detectors before selecting the frozen-feature architecture.
- **Incremental fitting:** independently fitted class prototypes and calibrated similarity thresholds on source-separated evidence, with shared visual features.
- **Edge deployment:** isolated CPU inference and request limits, behind the self-hosted public application, without a continuously running GPU workstation.
- **MLOps:** cross-host GPU scheduling, checkpoint recovery, feature/score reuse, versioned artifacts, checksum checks and release rollback.
- **Product delivery:** grew the production vocabulary from 12 to 237 classes; retained user control, monitored real-photo regressions and archived the R&D environment for maintenance.

## Engineering milestones

| Release | Active visual classes |
| --- | ---: |
| 1.3.0 | 12 |
| 1.3.3 | 24 |
| 1.3.4 | 44 |
| 1.3.5 | 49 |
| 1.3.7 | 59 |
| 1.3.9 | 237 |
| 1.3.10 (maintenance; unchanged vision) | 237 |
| 1.4.1–1.4.3 (Phase II and maintenance) | 237 |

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

## Project status

Phase II was deployed on 19 December 2026 after the first vision phase and the 18 December account maintenance release. Production remains online on the Raspberry Pi 5. Maintenance now focuses on reported issues. See the [public project showcase](https://hyatin.com/projects/cookwhat) for screenshots, bilingual presentation and the development timeline.

## Code and data availability

The checked-in Python source includes SQLAlchemy/SQLite, Pydantic, FastAPI web/API modules, ONNX Runtime-based vision inference, incremental prototype fitting, deployment scripts and tests. See [deployment and reproducibility](docs/DEPLOYMENT.md). Full production reproduction requires the separately archived release inputs, manifests, authorized weights and data. A static audit and focused candidate-policy tests were performed; see [verification](docs/SOURCE_SNAPSHOT.md).

No blanket open-source or redistribution license is asserted for the project, third-party weights, or datasets. See [data provenance](docs/DATASET.md) and [security](SECURITY.md).

**Creator / maintainer:** Hyatin (Weiyan Jiang)
