# System architecture

## 1.4.2 runtime boundary

The public site routes to one loopback FastAPI worker. The browser uses the configured base path. The identity bridge validates short-lived site assertions. Account writes require origin and session checks. The recipe catalog opens read-only, with an in-memory requirement index built at startup. The independent user SQLite store owns sessions, kitchens and favorites. Its startup migration is in `auth/store.py` and `web/accounts.py`. Recipe schema and ingestion run offline.

| Path | Responsibility |
|---|---|
| `backend/app/{auth,domain,recommendation,web}` | Online identity, catalog, classification, ranking, API and bundled UI |
| `backend/app/vision/upload.py` | Shared framing for the optional Unix socket gateway |
| Other Vision modules and training scripts | Separately released worker and frozen research, excluded from the Web package |
| `backend/app/{database,ingestion}`, `data/{seed,fixtures,manifests}` | Database helpers, ingestion, sample and test data |
| `scripts`, `tests`, `deploy`, `docs` | Offline maintenance, verification, release tooling and records |
| Staging, archives, caches, SQLite files, models and photos | External artifacts. Never publish from an unfiltered working directory |

The API checks availability separately from ranking. Only matched required foods, seasonings and equipment qualify for ready results. An explicit false `use_saved_kitchen` bypasses saved defaults. Omission retains legacy account behavior. Cuisine filters include descendants. Sorting precedes slicing each result group.

[Back to overview](../README.md)

## Two separate lifecycle paths

```mermaid
flowchart TD
    A[Licensed source candidates] --> B[Deduplication and source grouping]
    B --> C[Teacher semantic and region evidence]
    C --> D[Ontology mapping and quality control]
    D --> E[Training and held-out evaluation manifests]
    E --> F[RTX GPU: cached SigLIP features]
    F --> G[Specialist heads and calibration]
    G --> H[Versioned release bundle]
    H --> I[Pi 5 private acceptance]
    I --> J[Public service with rollback]
```

Offline teachers assist the creation and review of training evidence. They are not dependencies on the production request path. The production backend, website, database and vision worker are hosted on the maintainer's Raspberry Pi 5; the visitor's device only captures/uploads the image and interacts with the application. Training tasks were paused at the final release; the deployed service is designed to operate independently of the Windows GPU workstation.

## Online service

| Layer | Responsibility |
| --- | --- |
| Mainweb | User-facing web entry, localization, photo interaction and navigation |
| API / vision worker | Bounded upload decoding, job isolation, multiscale overlapping crops, local feature encoding and scoring |
| Confirmation layer | Exposes candidate suggestions and uncertainty; accepts user corrections |
| Ingredient ontology | Canonical IDs, localized names, aliases, hierarchy and ingredient roles |
| Recommendation engine | Recall based on selected ingredients; ranks relevance separately from feasibility, identifies missing components |
| Recipe and account storage | SQLite-backed recipe catalogues, stable IDs, favorites and kitchen preferences; Supabase Auth is the authoritative account identity store |
| Public boundary | Reverse proxy / tunnel and service supervision; private deployment configuration withheld |

The core recognition design uses a shared frozen SigLIP 2 encoder. The standard tier supports fused prototype/text similarity, linear and MLP scoring; the incremental Beta tier uses a 185 × 768 prototype matrix with calibrated per-class floors. Thus 237 describes supported ingredient classes, not 237 independently executed networks. New prototype rows do not require retraining the shared encoder, but candidate competition and aggregation can affect the final output. Crop scheduling balances recognition coverage against the request budget. The Pi CPU is the production inference device; the GPU development workstation is not part of the serving path.

## Shared accounts and email (1.3.10)

Mainweb bridges Supabase Auth identity to CookWhat and provides email verification and password recovery through Brevo SMTP Relay, backed by persistent local SQLite counters. These external services handle account identity and transactional email, not photo inference. The canonical app entry is `/cookwhat`; the existing `/cook/api/v1/` and `/cook/static/` contracts are retained. The model and recommendation engine are unchanged. See [account architecture](ACCOUNTS.md).

## Recommendation quality

The system distinguishes a dish's main ingredients from seasonings and equipment. A user with potato and beef should not miss potato beef stew solely because several seasonings are absent. Generic ingredient names can relate to more specific cuts, without silently claiming those cuts are identical. User exclusions and uncertain allergen evidence are treated separately from the visual prediction.

## Evidence scope

The selected 1.3.9-era source snapshot includes the Python domain, database, ingestion, recommendation, auth, web and vision modules. Key implementations are [recommendation engine](../backend/app/recommendation/engine.py), [vision runtime](../backend/app/vision/runtime.py), [candidate policy](../backend/app/vision/providers/presence_policy.py), [SigLIP encoder](../backend/app/vision/providers/siglip2.py) and [release builder](../scripts/build_vision237_release.py). The archived production bundle and weights are not included. The repository retains host-oriented scripts and must not be treated as a public installer; private production assets, keys and host configuration are withheld.
