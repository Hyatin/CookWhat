# System architecture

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

Offline teachers assist the creation and review of training evidence. They are not dependencies on the production request path. Training tasks were paused at the final release; the deployed service is designed to operate independently of the Windows GPU workstation.

## Online service

| Layer | Responsibility |
| --- | --- |
| Mainweb | User-facing web entry, localization, photo interaction and navigation |
| API / vision worker | Bounded upload decoding, job isolation, multiscale overlapping crops, local feature encoding and scoring |
| Confirmation layer | Exposes candidate suggestions and uncertainty; accepts user corrections |
| Ingredient ontology | Canonical IDs, localized names, aliases, hierarchy and ingredient roles |
| Recommendation engine | Recall based on selected ingredients; ranks relevance separately from feasibility, identifies missing components |
| Recipe and account storage | SQLite-backed catalogues; stable recipe IDs, favorites and kitchen preferences |
| Public boundary | Reverse proxy / tunnel and service supervision; private deployment configuration withheld |

The core recognition design shares a frozen encoder across all heads. The added heads are inexpensive relative to repeated image encoding, so class expansion does not imply 237 independent backbone invocations. Crop scheduling balances detection coverage against the request budget.

## Recommendation quality

The system distinguishes a dish's main ingredients from seasonings and equipment. A user with potato and beef should not miss potato beef stew solely because several seasonings are absent. Generic ingredient names can relate to more specific cuts, without silently claiming those cuts are identical. User exclusions and uncertain allergen evidence are treated separately from the visual prediction.

## Evidence scope

The historical GitHub M1 tree includes the Python domain, database, ingestion and recommendation modules. The web service and vision pipeline described above are from later production release reports and are not yet checked into this source tree. No internal network topology, credentials or private deployment paths are published here.
