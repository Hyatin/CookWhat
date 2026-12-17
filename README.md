# CookWhat

**Edge AI-powered ingredient recognition & recipe recommendation**

[Live demo](https://hyatin.com/cook/) · [简体中文](README.zh-CN.md) · [Architecture](docs/ARCHITECTURE.md) · [Model card](docs/MODEL_CARD.md)

CookWhat answers a practical question: **What can I cook with the ingredients I already have?** It connects a bilingual recipe knowledge base and ingredient-aware recommendation engine to an on-device computer vision pipeline running on a Raspberry Pi 5.

Select ingredients manually, or upload a photograph, review the suggested ingredients, and discover recipes ranked by what you have, what is missing and what kitchen equipment is available.

## Release snapshot — 17 December 2026

| Measure | Reported production result |
| --- | --- |
| Deployed release | 1.3.9 Beta |
| Recognition vocabulary | 237 active classifier heads |
| Recognition tiers | 52 standard + 185 optional Beta (enabled by default) |
| Recipe catalogue | 2,855 active recipes / 2,703 distinct dishes at the verified 1.2.1 baseline |
| Ingredient ontology | 1,181 canonical ingredients at the 1.2.1 baseline |
| Public photo processing | P95 15.86 s in a 17-photo browser acceptance run |
| Production inference | Raspberry Pi 5, local CPU |
| Development compute | RTX 3070 Ti laptop GPU (8 GB), Windows/WSL2 |
| Project phase | Deployed; concentrated training paused |

The numbers are release-report measurements, not independently reproduced from this repository. In particular, 237 is the number of active classes, **not an accuracy score**. Beta suggestions may contain false positives and omissions. Every candidate requires human confirmation.

> **Repository scope:** this repository contains a selected 1.3.9-era source snapshot from the maintainer's Pi working tree, including web/API code, recommendation logic, vision inference, incremental fitting, release assembly and tests. The production catalogue, model weights, complete training evidence, generated bundles and some host-specific deployment inputs remain in the private archive. Cloning the repository does **not** recreate the exact deployed service.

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
    C --> D[237 specialist classification heads]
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

## Engineering milestones

| Release | Active visual classes |
| --- | ---: |
| 1.3.0 | 12 |
| 1.3.3 | 24 |
| 1.3.4 | 44 |
| 1.3.5 | 49 |
| 1.3.7 | 59 |
| 1.3.9 | 237 |

## Technical documentation

| Document | Scope |
| --- | --- |
| [Architecture](docs/ARCHITECTURE.md) | Data, recommendation, inference and deployment boundaries |
| [Dataset](docs/DATASET.md) | Provenance, ontology, annotation and leakage controls |
| [Training & experiments](docs/TRAINING.md) | Model selection, teacher-assisted labels, specialist heads and lessons learned |
| [Model card](docs/MODEL_CARD.md) | Intended use, limitations and inference behavior |
| [Benchmarks](docs/BENCHMARKS.md) | Measured latency and evaluation scope |
| [Deployment & reproducibility](docs/DEPLOYMENT.md) | Historical quickstart, production deployment and archive boundaries |
| [Privacy & security](SECURITY.md) | Data handling and responsible reporting |
| [Changelog](CHANGELOG.md) | Release milestones |
| [Roadmap](ROADMAP.md) | Future research, not shipped capabilities |
| [Historical M1 README](docs/M1-README.md) | Original quickstart and baseline documentation |
| [Source snapshot verification](docs/SOURCE_SNAPSHOT.md) | Source integration, static checks and focused synthetic tests |

## Project status

The first development phase concluded on 17 December 2026. Production remains online; research schedulers have been disabled and historical artifacts archived. Maintenance is driven by observed defects and user feedback rather than continuous background training.

## Code and data availability

The checked-in Python source includes SQLAlchemy/SQLite, Pydantic, FastAPI web/API modules, ONNX Runtime-based vision inference, incremental prototype fitting, deployment scripts and tests. See [deployment and reproducibility](docs/DEPLOYMENT.md). Full production reproduction requires the separately archived release inputs, manifests, authorized weights and data. A static audit and focused candidate-policy tests were performed; see [verification](docs/SOURCE_SNAPSHOT.md).

No blanket open-source or redistribution license is asserted for the project, third-party weights, or datasets. See [data provenance](docs/DATASET.md) and [security](SECURITY.md).

**Creator / maintainer:** Hyatin (Weiyan Jiang)
