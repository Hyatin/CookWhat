# CookWhat

**Edge AI-powered ingredient recognition & recipe recommendation**

[Project showcase](https://hyatin.com/projects/cookwhat) · [Live demo](https://hyatin.com/cookwhat) · [简体中文](README.zh-CN.md) · [Architecture](docs/ARCHITECTURE.md) · [Model card](docs/MODEL_CARD.md)

CookWhat answers a practical question: **What can I cook with the ingredients I already have?** It connects a bilingual recipe knowledge base and ingredient-aware recommendation engine to a self-hosted computer vision pipeline running on a Raspberry Pi 5 edge server.

Select ingredients manually, or upload a photograph, review the suggested ingredients, and discover recipes ranked by what you have, what is missing and what kitchen equipment is available.

## Release snapshot — 18 December 2026

| Measure | Reported production result |
| --- | --- |
| Deployed application | 1.3.10 (vision 1.3.9 Beta) |
| Recognition vocabulary | 237 active ingredient classes |
| Recognition tiers | 52 standard + 185 optional Beta (enabled by default) |
| Recipe catalogue | 2,855 active recipes (production data rechecked on 17 Dec 2026); 2,703 distinct dishes at the 1.2.1 baseline |
| Ingredient ontology | 1,181 canonical ingredients (production data rechecked on 17 Dec 2026) |
| Public photo processing | P95 15.86 s in the 1.3.9 17-photo browser acceptance run |
| Production backend / inference | Self-hosted Raspberry Pi 5, CPU-only inference |
| Development compute | RTX 3070 Ti laptop GPU (8 GB), Windows/WSL2 |
| Project phase | Deployed · maintenance phase |

The figures are documented production acceptance measurements and a 17 December 2026 read-only catalogue recheck, not independently reproduced from this repository. In particular, 237 is the number of active classes, **not an accuracy score**. Beta suggestions may contain false positives and omissions. Every candidate requires human confirmation.

> **Repository scope:** this repository contains a selected 1.3.9-era source snapshot with the 1.3.10 maintenance increment from the maintainer's Pi working tree, including web/API code, recommendation logic, vision inference, incremental fitting, release assembly and tests. The production catalogue, model weights, complete training evidence, generated bundles and some host-specific deployment inputs remain in the private archive. Cloning the repository does **not** recreate the exact deployed service.

## 1.3.10 maintenance release — 18 December 2026

The public application now uses [hyatin.com/cookwhat](https://hyatin.com/cookwhat). Legacy page URLs redirect to the canonical route; existing `/cook/api/v1/` and `/cook/static/` paths remain compatible.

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
- Chinese/English recipe descriptions and cooking steps; Dutch ingredient search.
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
    J[(Bilingual recipe catalogue)] --> I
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

The first concentrated development phase concluded on 17 December 2026. The 18 December application maintenance release did not restart research. Production remains online on the Raspberry Pi 5; research schedulers have been disabled and historical artifacts archived. The project is in maintenance, with improvements driven by observed defects and user feedback rather than continuous background training. See the [public project showcase](https://hyatin.com/projects/cookwhat) for screenshots, bilingual presentation and the development timeline.

## Code and data availability

The checked-in Python source includes SQLAlchemy/SQLite, Pydantic, FastAPI web/API modules, ONNX Runtime-based vision inference, incremental prototype fitting, deployment scripts and tests. See [deployment and reproducibility](docs/DEPLOYMENT.md). Full production reproduction requires the separately archived release inputs, manifests, authorized weights and data. A static audit and focused candidate-policy tests were performed; see [verification](docs/SOURCE_SNAPSHOT.md).

No blanket open-source or redistribution license is asserted for the project, third-party weights, or datasets. See [data provenance](docs/DATASET.md) and [security](SECURITY.md).

**Creator / maintainer:** Hyatin (Weiyan Jiang)
