# Dataset engineering and provenance

[Back to overview](../README.md)

## Recipe ontology

The production 1.2.1 release reported 2,855 active recipes, 2,703 independent dishes and 1,181 canonical ingredients. The 17 December 2026 portfolio publication rechecked 2,855 active recipes and 1,181 ingredient rows directly against the production catalogue in read-only mode; the distinct-dish count remains a historical 1.2.1 baseline. Recipe names, ingredients and steps were maintained in Chinese and English. Standardized IDs, alias mappings, ingredient roles, recipe variant relationships and equipment were reviewed separately. Four unresolved recipes remained isolated at that release.

The GitHub source snapshot retains a historical HowToCook source manifest at [data/manifests/howtocook.json](../data/manifests/howtocook.json), including a pinned revision and recorded source license. It also contains small seed fixtures and selected mappings, including ingredient aliases, kitchen equipment and allergen evidence. This is not the later complete production catalogue. Selected vision class definitions and an identity/hash manifest are included; they do not contain the full training image corpus or the fitted production weight matrices. Provenance and licensing are recorded where evidence exists, with unknown legacy sources explicitly left uncertain.

## Vision corpus

The offline research pipeline acquired and reviewed source images from Open Images, LVIS and targeted Wikimedia Commons queries, supplemented by independently held-out scene images. Data source identity, original annotations, license metadata, image hashes and source grouping were retained in the private research archive.

A major early audit reconciled **8,502 images and 30,200 source boxes** against the full FP32 teacher-review evidence. This was an evidence coverage count, not the number of approved training labels. Early visual inspection showed that source annotations could include packaging graphics, prepared meals or other out-of-scope targets. The project avoided equating publicly available labels with verified raw ingredient ground truth.

Quality controls included:
- Exact hash deduplication and near-duplicate/source-group separation between splits.
- Mapping visual categories to canonical ingredient IDs and raw/processed states.
- Grounding DINO localization, SAM 2.1 region evidence and Qwen/InternVL semantic review.
- Human-reviewed calibration subsets; one 84-image review recorded 83 confirmations and one pumpkin correction.
- Partial-label treatment and explicitly known positive/negative evidence rather than assuming unmarked objects were absent.
- Targeted sources and difficult negatives for long-tail classes.

A separate early product index reported 676,933 deduplicated GTINs; the index is research infrastructure, not proof of production barcode recognition. Ambiguous identities and unverified allergens remain uncertain.

## Licensing and availability

Availability is not permission to redistribute. The archive retains source-level metadata and attribution requirements; these must be reviewed before releasing images or third-party model weights. Freiburg Groceries was excluded from the planned release model due to its commercial-use restrictions as recorded in project reports. No full image corpus, production database or user photo collection is distributed by this repository.

## Limitations

There is no claim of a fully human-labeled gold-standard corpus covering all 237 deployed classes. Final class coverage, evidence quality and evaluation sample sizes differ. Exact final per-class training counts and manifests may be recovered from the private archive, subject to permission; they are not published or independently validated here.
