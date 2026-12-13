# AGENTS.md �� CookWhat

## 1. Project Overview

**CookWhat** is a local-first web application that helps users decide what they can cook from ingredients they currently have.

The primary user flow is:

1. Take or upload one or more photos of available ingredients.
2. Detect candidate ingredients locally.
3. Let the user confirm, remove, modify, or manually add ingredients.
4. Combine the current-session ingredients with the user's saved staple ingredients and seasoning/equipment settings.
5. Recommend recipes in two primary groups:

   * **Can cook now**
   * **Can cook after adding a small number of ingredients**
6. Let the user filter or rank results by cooking difficulty, cooking time, seasoning complexity, equipment availability, dietary preferences, etc.

The recipe collection should be:

* **Chinese cuisine first and deepest**
* supplemented by common dishes from around the world
* designed to eventually contain thousands or tens of thousands of recipes
* easy to expand entirely through backend data ingestion without requiring frontend changes

The intended production environment is a **Raspberry Pi 5**.

The final public entry point is expected to be:

```text
https://hyatin.com/cook
```

However, CookWhat must remain an **independent project and service**. It should not be tightly coupled to the source tree of the main personal website.

---

# 2. Core Product Principles

## 2.1 Local-first and zero-token runtime

Normal user requests must not depend on paid LLM APIs or token-based AI services.

The production request path should not require:

* OpenAI API
* Anthropic API
* Gemini API
* other paid generative AI APIs
* any service that creates a recurring per-request token cost

AI/LLMs may be used **offline during development or data preparation**, for example:

* normalizing imported recipes
* extracting structured data
* generating candidate ingredient mappings
* detecting likely duplicates
* assisting with translation
* assisting with classification

Any AI-generated or AI-normalized data must be converted into persistent structured data before production use.

Runtime goal:

```text
User request
�� local backend
�� local recipe database
�� local recommendation engine
�� local vision inference
�� response
```

No token consumption should be required.

---

## 2.2 User interaction is part of the recognition system

Computer vision output must never be treated as infallible.

The intended interaction is:

```text
photo
�� detection
�� candidate ingredients
�� user confirmation / correction
�� recommendation
```

Users must always be able to:

* remove an incorrectly detected ingredient
* change a detected ingredient
* manually add an ingredient
* upload another image and merge the results
* continue without image recognition by entering ingredients manually

If confidence is low, prefer asking the user to choose between a few reasonable candidates rather than pretending the result is certain.

Example:

```text
This looks like:

[ Beef ]
[ Pork ]
[ Other ]
```

Image recognition must not become a hard dependency that blocks the rest of the application.

---

# 3. Persistence Model

CookWhat is **not intended to be a detailed household inventory management system**.

Do not turn the project into a system that requires users to continuously maintain exact pantry inventory.

## 3.1 Data that may be stored persistently for logged-in users

Stable or semi-stable user settings may be saved:

* staple ingredients
* seasoning profile
* custom seasoning availability
* kitchen equipment
* default number of servings
* cooking difficulty preference
* cooking-time preference
* dietary preferences
* dietary exclusions
* other long-term user preferences

Examples of staple ingredients:

```text
rice
eggs
flour
pasta
cooking oil
```

These represent things the user usually has, not guaranteed real-time stock.

The user must be able to temporarily exclude a saved staple from the current cooking session without necessarily removing it from their saved defaults.

Example:

```text
Eggs �� saved staple

[Exclude for this session]
```

---

## 3.2 Data that should NOT normally be stored persistently

Ingredients detected from today's photos should normally remain part of the **current cooking session only**.

Example:

```text
tomato
beef
potato
bok choy
```

Do not build permanent inventory history around this by default.

Avoid unnecessary features such as:

* exact stock decrement
* automatic consumption tracking
* inferred expiry dates
* household inventory reconciliation
* detailed food-history tracking

unless explicitly added as a future product requirement.

---

## 3.3 Uploaded photos

Uploaded ingredient photos should not be treated as long-term user data.

The preferred model is:

```text
upload
�� temporary processing
�� recognition
�� discard
```

The application should retain structured detection results for the current session, not indefinitely retain the original user photo.

Future opt-in datasets for model improvement must be explicitly separated from normal application behavior.

---

# 4. Authentication

CookWhat is currently the first feature on the personal website that requires user accounts.

Authentication should therefore be designed as a reusable `hyatin.com` capability even if its first consumer is CookWhat.

Do not tightly couple authentication logic to recipe-specific domain code.

Anonymous users should still be able to use the primary workflow:

```text
upload / enter ingredients
�� edit ingredients
�� configure filters
�� receive recipe recommendations
```

Login is primarily needed to persist:

* staple ingredients
* seasoning settings
* equipment
* user preferences
* possibly future favorites/history

Do not force registration before the user can try the core functionality.

For browser authentication, prefer:

```text
server-side session
+
Secure HttpOnly cookie
```

over JWT stored in localStorage.

Password storage must use a modern secure password hashing algorithm such as Argon2id.

Production authentication must eventually include appropriate:

* HTTPS
* rate limiting
* secure cookies
* CSRF protection where relevant
* input validation
* upload validation
* brute-force protection

Do not prematurely overbuild the account system during early milestones.

---

# 5. Recipe Recommendation Model

CookWhat has two primary recommendation groups.

## 5.1 Can Cook Now

A recipe belongs here when all essential requirements are satisfied through:

* current-session ingredients
* manually entered ingredients
* saved staple ingredients
* seasoning profile
* accepted substitutions
* available required equipment

Optional ingredients and garnish must not prevent a recipe from entering this group.

A recipe may still belong here if a reasonable substitution is used.

Example:

```text
Guanciale unavailable
Pancetta available
�� acceptable substitution
�� recipe may still be "Can Cook Now"
```

The UI should indicate substitutions when relevant.

---

## 5.2 Add a Few Ingredients

Recipes that are close to being possible should appear here.

Do not rank only by number of missing ingredients.

Consider:

* number of missing essential ingredients
* importance/weight of missing ingredients
* whether substitutes exist
* seasoning requirements
* equipment requirements
* overall recipe match
* user preferences

For example, missing coriander should generally be considered less significant than missing chicken breast.

The recommendation engine should distinguish:

```text
missing_count
```

from:

```text
missing_weight
```

---

# 6. Recommendation vs Availability

Keep these concepts separate.

## Availability

Determines whether the recipe can technically be made.

Examples:

* core ingredients present
* required ingredients present
* required equipment available
* seasoning conditions satisfied
* valid substitutions available

## Preference / Ranking

Determines how strongly the recipe should be recommended.

Examples:

* fewer seasonings preferred
* easier cooking preferred
* shorter cooking time preferred
* user prefers certain cuisines
* high ingredient utilization
* fewer missing ingredients

A recipe that is technically possible should not automatically disappear just because it is not the user's ideal preference.

Preference should primarily affect ranking unless the setting is explicitly defined as a hard constraint.

---

# 7. Seasoning Profiles

Support seasoning availability as a first-class concept.

Suggested profiles:

```text
BASIC
WELL_STOCKED
MINIMAL
CUSTOM
```

Possible semantics:

## BASIC

Assume only very basic seasonings such as:

* salt
* sugar
* common cooking oil
* black pepper

## WELL_STOCKED

Assume a broader common household seasoning collection.

For Chinese-oriented users this may include configurable items such as:

* light soy sauce
* dark soy sauce
* vinegar
* cooking wine
* starch
* garlic
* ginger
* chili
* sesame oil

Do not hardcode one cultural pantry as universally correct.

## MINIMAL

This is mainly a ranking preference.

Prefer recipes requiring fewer seasonings and simpler seasoning combinations.

Do not automatically declare complex-seasoning recipes impossible if the required seasonings are otherwise available.

## CUSTOM

Allow the user to specify exactly which seasonings are normally available.

---

# 8. Cooking Difficulty

Do not define cooking difficulty only by step count.

Difficulty may eventually consider:

* number of active steps
* active cooking time
* preparation complexity
* timing sensitivity
* heat-control sensitivity
* number of simultaneous operations
* required techniques
* marinades
* fermentation
* frying
* baking
* dough handling
* sauce preparation
* special equipment

Public-facing difficulty may be represented as:

```text
EASY
NORMAL
ADVANCED
```

Internally preserve enough structured information that difficulty scoring can evolve later.

---

# 9. Ingredient Ontology

Ingredients must not be represented only as arbitrary display strings.

Use canonical ingredient IDs.

Example:

```text
ingredient_id = tomato
```

Localized names and aliases are separate data.

Example:

```text
tomato

zh-CN:
- ����
- ������

en:
- tomato

nl:
- tomaat
```

Support ingredient hierarchy and relationships.

Example:

```text
cheese
������ mozzarella
������ parmesan
������ cheddar
������ gouda
```

Example:

```text
soy_sauce
������ light_soy_sauce
������ dark_soy_sauce
������ japanese_soy_sauce
```

The ontology should support determining when:

* a parent category satisfies a broad recipe requirement
* a specific subtype is required
* one ingredient is related but not interchangeable
* two ingredients are valid substitutes

Do not use localized ingredient names as database primary identifiers.

---

# 10. Ingredient Substitution

Substitution must be modeled independently from recipe text.

Do not reduce substitution to a simple boolean relationship.

Support quality levels such as:

```text
EQUIVALENT
GOOD
ACCEPTABLE
CHANGES_RECIPE
```

Potential substitution information includes:

```text
from_ingredient
to_ingredient
quality
ratio
context
flavor_change
notes
```

Examples:

```text
shallot �� onion
GOOD
```

```text
guanciale �� pancetta
GOOD
```

```text
parmesan �� gouda
ACCEPTABLE / CHANGES_RECIPE
```

Do not use substitution logic to incorrectly claim that entirely different dishes are the same recipe.

Example:

```text
beef �� tofu
```

may often represent a different dish variant rather than a simple substitution.

---

# 11. Recipe Ingredient Roles

Recipe ingredients should support at least these roles:

```text
CORE
REQUIRED
SEASONING
OPTIONAL
GARNISH
```

Semantics:

## CORE

Defines the identity of the dish.

Missing a core ingredient normally means the dish cannot be considered directly available unless a recognized variant/substitution exists.

## REQUIRED

Needed to execute the recipe but does not necessarily define the dish identity.

## SEASONING

Flavoring, sauces, spices, aromatics, etc.

May interact with the user's seasoning profile.

## OPTIONAL

Can be omitted without preventing the recipe from being made.

## GARNISH

Primarily presentation or finishing.

Must not normally affect availability.

---

# 12. Dish vs Recipe Variant

Do not treat every external recipe record as a separate user-facing dish.

Use a two-level model:

```text
Dish
������ RecipeVariant
```

Example:

```text
Yu Xiang Rou Si
������ traditional
������ home_style
������ simplified
```

Example:

```text
Carbonara
������ traditional
������ easy_home_version
```

The recommendation engine should generally recommend the **Dish**, then select or show an appropriate recipe variant.

This avoids duplicate results such as:

```text
������˿
������˿
������˿
������˿
```

after importing multiple recipe sources.

---

# 13. Cuisine Model

Chinese cuisine is the primary coverage target.

Do not model all Chinese food simply as:

```text
Chinese
```

Support hierarchical or regional categorization such as:

```text
Chinese
������ Sichuan
������ Shandong
������ Cantonese
������ Jiangsu
������ Zhejiang
������ Fujian
������ Hunan
������ Anhui
������ Northeastern
������ Northwestern
������ Yunnan
������ Guizhou
������ Xinjiang
������ Home-style
������ ...
```

International cuisine should also support regional/substyle information where useful.

The UI does not need to expose the full taxonomy initially, but the backend schema must allow it.

---

# 14. Recipe Data Strategy

CookWhat should maintain its own canonical internal recipe database.

External data sources are inputs, not runtime dependencies.

The required ingestion architecture is:

```text
External Source
�� Importer
�� Raw / Staging
�� Parsing
�� Normalization
�� Ingredient Mapping
�� Dish Matching / Deduplication
�� Validation
�� Publish
�� Canonical Recipe Database
```

External schemas must not leak into the main application domain model.

Each source should have a dedicated importer when practical.

Example:

```text
backend/app/importers/
������ howtocook.py
������ wikibooks.py
������ open_recipes.py
������ manual_json.py
������ ...
```

Adding a new recipe source should primarily require backend ingestion work, not frontend changes.

---

# 15. Recipe Source and Licensing

Every imported recipe should retain provenance information.

At minimum preserve:

```text
source
source_recipe_id
source_url
license
attribution
imported_at
```

Do not assume that publicly accessible recipes are automatically free to republish.

Do not scrape and republish copyrighted recipe descriptions, instructions, or photographs without appropriate rights.

The ingestion system must make it possible to distinguish recipes/data by licensing requirements.

Images require particularly careful provenance handling.

---

# 15a. Ingestion Principles

These principles govern how external recipe data enters the canonical database.

## External source is input, not domain

External data formats, field names, and structures must not leak into the canonical domain model.

Each source has its own importer. The canonical schema is source-agnostic.

## Unknown must not be invented

If a field value is unknown (servings, time, difficulty, quantity), it must remain NULL.

Do not substitute defaults (e.g., `servings or 2`, `difficulty or "NORMAL"`).

NULL means "unknown", not "use default".

## No silent drops

Every ingredient in a source recipe must appear in the published canonical recipe, or the recipe must be quarantined.

Unresolved CORE/REQUIRED ingredients → quarantine (ERROR).

Unresolved SEASONING ingredients → warning. If the recipe is published, unresolved SEASONING must be preserved as placeholder ingredients (`_unresolved:<name>`) so the requirement is never silently lost.

Unresolved OPTIONAL/GARNISH ingredients may be dropped with a warning.

## Provenance and license required

Every published recipe variant must carry:

- source_id
- source_path (relative path within source repo)
- source_content_hash (SHA-256 of original file, truncated to 16 hex chars)

The source must have a valid license recorded in the manifest.

## Stage before publish

Recipes must pass through: discover → parse → normalize → map → validate → publish.

Validation errors (ERROR) block publish. Validation warnings (WARNING) allow publish.

No recipe may bypass validation to enter the canonical database.

## Unresolved semantic requirements cannot silently disappear

If a recipe requires an ingredient that cannot be mapped, the system must either:

1. Quarantine the recipe (for CORE/REQUIRED), or
2. Preserve the requirement as a placeholder ingredient (for SEASONING)

At no point may an unresolved requirement be silently discarded during publish.

## Publish must be idempotent

Running the same source data through the pipeline twice must produce zero new database rows on the second run.

Idempotency is enforced by content hash matching: if a recipe variant with the same source_content_hash and source_path already exists, it is skipped.

## Manual canonical data protected

Seed data and manually curated data (ingredients, dishes, substitutions, equipment, cuisine hierarchy) must not be overwritten by ingestion.

Ingestion creates new entries; it does not modify existing canonical data.

---

# 16. Canonical Recipe Structure

The long-term schema should support concepts equivalent to:

```text
Dish
RecipeVariant
RecipeIngredient
RecipeStep
Ingredient
IngredientName
IngredientAlias
IngredientRelation
IngredientSubstitution
Cuisine
Equipment
RecipeEquipment
RecipeTag
RecipeSource
```

A `RecipeVariant` should be able to represent:

```text
dish_id
name
variant_type
servings

prep_minutes
cook_minutes
active_minutes

difficulty
seasoning_complexity

source_id
license
status
```

A `RecipeIngredient` should support:

```text
recipe_id
ingredient_id

role

quantity
unit

optional
importance

notes
```

Exact implementation details may evolve during M0, but preserve these domain concepts unless a clearly better model is demonstrated.

---

# 17. Equipment

Kitchen equipment should be normalized.

Examples:

```text
wok
frying_pan
saucepan
oven
air_fryer
microwave
steamer
pressure_cooker
blender
food_processor
```

Recipes may specify equipment relationships such as:

```text
REQUIRED
PREFERRED
ALTERNATIVE
```

Example:

```text
air_fryer �� PREFERRED
oven �� ALTERNATIVE
```

Do not unnecessarily exclude recipes when an acceptable equipment alternative exists.

---

# 18. Quantity Handling

Ingredient quantities should be stored where available.

However, exact quantities should **not initially be a strict requirement for recipe availability**.

Image recognition cannot reliably infer precise food quantities.

Example:

```text
user has: 2 eggs
recipe says: 3 eggs
```

The system may indicate:

```text
Quantity may be insufficient
```

rather than automatically declaring the recipe impossible.

Keep quantity logic extensible for future improvements.

---

## CookWhat Vision mandatory workflow

Before any CookWhat Vision work, read the repository-root
`COOKWHAT_VISION_MASTER_TASK.md` and the current [Vision status](docs/vision/STATUS.md).
Use the master task as the long-term technical baseline. Preserve existing
repository and production safety rules, scope, quality standards, and release gates.
Verify checkpoints and active jobs before execution, then update the status,
experiment log, decision record, and artifact index linked from the status.

Follow the current phase in master task §1.3: expand ingredient coverage, train
eligible subsets promptly, and measure identity, localization, completeness,
and coverage separately. Preserve verified positive boxes from partial labels.
Treat unreviewed classes and regions as unknown during training, and reserve
fully verified examples for complete-scene evaluation. Prioritize a confirmed
ingredient-list workflow on the Pi, including correction and manual entry.
The current release is the CookWhat 1.3.0 Vision MVP. Reuse an existing model
and verify the whole-photo correction and recommendation flow before public
release. Show Beta status, actual supported ingredients and limits. Collect
only explicitly authorized structured feedback. Preserve privacy, independent
disable, rollback and existing business regression gates. Let active jobs
finish and retain the supervisor with new experiments paused. The 300-class
target and distillation are follow-up maintenance work. Keep deterministic
restart, provenance and batch logs.

For Vision 300 Beta, traceable weak labels, pseudo-labels and partial targets
can enter weighted experimental training without manual signoff per class or
source. Keep Gold and independent evaluation distinct. Do not generate batches
requiring user review. The historical eight-class fixed-detector gates apply
only to that historical pipeline. Use the master's basic product acceptance
for the authorized Beta release.


# 19. Vision Architecture

## Core Principles

Vision is **advisory, not authoritative**. The user can always correct, remove, or override any detected ingredient.

Vision outputs canonical Ingredient IDs — never display names or raw model labels.

Unknown labels never create new canonical ingredients. Unknowns are returned as `UNKNOWN` status.

Production inference is **local** — no external API calls, no token cost.

Model licenses must be verified before production use. License is a hard gate.

The vision provider is **replaceable** behind the `VisionRecognizer` protocol.

User photos are not persisted by default — processing is transient.

Target hardware benchmark precedes production selection — desktop/GPU benchmarks do not count.

## Architecture (M2 Implementation)

```text
Photo
→ preprocessing (validate, EXIF, RGB, resize)
→ VisionRecognizer.recognize(image_path)
→ postprocessing (confidence policy, NMS)
→ canonical ID mapping (vocabulary + label_mappings)
→ RecognitionResult (detections, bbox, candidates, status)
→ user confirmation
```

### Stable API

```python
class VisionRecognizer(Protocol):
    @property
    def model_id(self) -> str: ...
    def recognize(self, image_path: Path) -> RecognitionResult: ...
```

### Key Types

- `RecognitionResult` — complete recognition output with detections and metadata
- `Detection` — single detection with bbox, candidates, and status
- `IngredientCandidate` — a candidate ingredient with confidence
- `BBox` — normalized bounding box [0, 1]
- `DetectionStatus` — CONFIDENT / REVIEW / AMBIGUOUS / UNKNOWN
- `ConfidencePolicy` — configurable thresholds (high, low, ambiguity_gap)
- `VisionVocabulary` — vision-eligible ingredients and label mappings

### Confidence Policy

```text
CONFIDENT: top confidence >= high_threshold AND gap >= ambiguity_gap
AMBIGUOUS: top confidence >= low_threshold BUT gap < ambiguity_gap
REVIEW:    top confidence >= low_threshold BUT < high_threshold
UNKNOWN:   top confidence < low_threshold
```

Default thresholds: high=0.70, low=0.35, gap=0.10

Every vision candidate requires explicit user confirmation before entering recommendation inputs.

### Experimental Vision Provider

OWL-ViT remains an optional offline prototype. No model is currently selected for production.
See docs/recovery/PROJECT_RECOVERY_AUDIT.md for measured Pi performance and model limitations.

### Vision Vocabulary

Separate from the canonical Ingredient Ontology. Vision vocabulary lives in `data/vision/`.

Vision-eligible ingredients: vegetables, meat, seafood, tofu, fruit, common processed foods.

Excluded: powders, crystals, liquids, sauces, packaged goods (salt, sugar, soy sauce, oil, etc.).

### Provider Isolation

Provider-specific code lives in `backend/app/vision/providers/`.

The recommendation engine only receives canonical ingredient IDs — it never sees model labels or provider names.

Vision must never auto-create new canonical ingredients. Unknowns → `UNKNOWN` status only.

## 19a. Fixed Detector Data Engineering

The fixed-vocabulary detector (8 classes) follows these data engineering principles.

### Data Versioning

Each dataset version is a separate directory (`fixed_detector/`, `fixed_detector_v2/`).
No version overwrites a previous version. Training results are tied to dataset version.

### Acquisition Accounting

Acquisition gap is measured as **class-image incidences**, not physical image count.
- 197 total incidence gap across 8 classes (target_total - v1_total)
- Gap includes both train and dev requirements
- Candidate pool model: acquire → provenance/group/duplicate processing → group-aware split → final gate check
- Do NOT pre-split acquisitions into train/dev before processing

Per-class targets:
- Train: ≥ 40 per class (all ≥ 50 preferred)
- Dev: ≥ 10 per class
- High priority: bell_pepper, broccoli, carrot, potato
- Medium priority: chicken
- Low priority: egg, mushroom, tomato

### Hard-Negative Lifecycle

Hard negatives have explicit roles:
- `calibration_only`: per-class negatives for AP calibration. NEVER enters training.
- `evaluation_negative`: multi-class negatives for mAP evaluation. NEVER enters training.
- `train_negative`: requires M2.5F verification before entering training.

Hard negatives must NOT contain target-class bboxes. They are unlabeled images, not background crops.

### COCO Bbox Validation

Canonical bbox format is **COCO pixel-space**: `[x, y, width, height]` in pixels.
NOT normalized [0,1]. NOT YOLO format. Validation rules: x ≥ 0, y ≥ 0, w > 0, h > 0,
x + w ≤ image_width, y + h ≤ image_height.

YOLO normalized export is a separate export gate, not a validation gate.

### Group-Aware Split

Same physical scene must not appear in both train and dev. Group identity priority:
1. `source_group_id` (for cross-domain: OpenImages, VegFresh)
2. `capture_session_id` (for self-captured)
3. pHash distance ≤ 6 (for within-domain near duplicates)

Cross-split exact duplicate (same content_sha256) → BLOCK.
Cross-split pHash/group near duplicate → BLOCK.

### Domain Group Semantics

`source_provider` identifies the source (e.g., `self`, `open_images`). It is NOT a domain group.
`source_group_id` is the atomic group for split policy (must not span train/dev).
`capture_session_id` is required for self-captured images. Same scene/arrangement = same session.
`domain_group_id` is used for H3 dev CookWhat-domain group diversity:
- Self-captured: `domain_group_id = capture_session_id`
- External: derived from collection/session/source_group info
- `source_provider = "self"` must NOT be used as a domain group ID

### Domain Dev Gate

Dev set must contain ≥ 3 distinct CookWhat-domain groups per class. Multi-camera captures
from the same capture_session_id count as one group. source_provider is NOT a domain group.

### Hard Negatives

Each target class has a set of hard-negative classes (visually similar but different).
Hard negatives are collected as unannotated images for confidence calibration.
Only positive annotations count toward per-class coverage metrics.

### V1 Baseline Anchor

V1 train (183 images) and V1 dev (44 images) are frozen for M2.5D baseline comparison.
- V1 train: `preferred_split = train`, `split_lock = true`
- V1 dev: `preferred_split = dev`, `split_lock = true`
- Locked images must NEVER be reassigned to satisfy 75/25 or coverage targets
- New acquisitions fill remaining gaps via group-aware allocator
- Cross-locked conflicts (exact/pHash/group leakage) → `BASELINE_SPLIT_CONFLICT = FAIL`

### Candidate Staging

V2 uses a candidate staging area before publishing to final splits:
- `candidates/positive/`: Ingested positive assets, not yet split
- `candidates/negative/`: Negative assets, not yet published
- `candidates/quarantine/`: Failed provenance/license/format/dedup
- `images/{train,dev}/`: Published ONLY by deterministic builder
- Acquisition tools must NEVER write directly to final train/dev

### Quality Gates

14 hard gates (BLOCK) and 6 soft gates (WARNING).

Hard gates:
- H1-H2: Train/dev image count thresholds
- H3: Dev domain groups ≥ 3 per class
- H4: Exact train/dev overlap (same content_sha256)
- H5: Group leakage (same source_group_id/capture_session across splits)
- H6: Perceptual cross-split leakage (pHash distance ≤ 6)
- H7: COCO bbox validation (pixel-space xywh)
- H8-H10: Canonical class IDs, ordering, image existence
- H11: Provenance completeness (legacy_unverified acceptable as explicit state)
- H12: License policy state recorded (unknown_legacy acceptable as explicit state)
- H13: Positive-only annotation coverage ≥ 80%
- H14: V1 baseline untouched

Soft gates: S1 class balance, S2 object size, S3 domain coverage, S4 hard negatives, S5 source diversity, S6 within-split duplicates.

### Provenance and License

Asset-level license metadata is required for every image (H11 BLOCK).
Required fields: image_id, source_provider, source_asset_id, source_url, acquired_at,
license_id, license_name, license_url, license_recorded_at, redistribution_allowed,
derivative_allowed, commercial_use_allowed, domain, source_group_id, domain_group_id,
content_sha256, perceptual_hash.

Conditional: capture_session_id + creator required for self-captured; source_asset_id +
acquired_at + license_recorded_at required for external.

Legacy V1 assets: provenance_status=legacy_unverified, license_status=unknown_legacy,
redistributable_with_dataset=false. State is explicit; fabricating license info is prohibited.

New external unknown license → quarantine. Eligibility flags: usable_for_local_training
is distinct from redistributable_with_dataset.

### Baseline Preservation

V1 data (`fixed_detector/`) and M2.5D training results are preserved as baseline.
V2 quality reports include V1 stats for comparison. V1 annotations and splits must never be modified.

### Training Readiness Gate

Training may begin ONLY when all hard gates pass and the user explicitly confirms.

# 20. Raspberry Pi Constraints

The production target is Raspberry Pi 5.

Design accordingly:

* avoid unnecessary heavyweight infrastructure
* avoid microservices unless justified
* avoid always-running large LLMs
* prefer efficient inference
* keep memory footprint reasonable
* bound image upload size
* bound image resolution before inference
* limit concurrent inference
* protect public endpoints from abuse
* ensure database operations remain lightweight

SQLite is acceptable and preferred initially unless a concrete limitation is demonstrated.

Do not introduce PostgreSQL, Redis, message queues, Kubernetes, etc. without a real demonstrated need.

---

# 21. Technology Direction

Preferred initial backend stack:

```text
Python
FastAPI
SQLite
SQLAlchemy or equivalent lightweight ORM/data layer
Pydantic
pytest
```

Vision will be added later.

Frontend technology should remain lightweight and should not be chosen during M0 unless necessary.

Avoid unnecessary infrastructure.

Prefer:

```text
simple
testable
replaceable
well-separated
```

over architecturally fashionable complexity.

---

# 22. Project Structure

The repository is expected to evolve roughly toward:

```text
CookWhat/
������ AGENTS.md
������ README.md
������ .gitignore
��
������ backend/
��   ������ app/
��       ������ domain/
��       ������ recommendation/
��       ������ database/
��       ������ importers/
��       ������ vision/
��       ������ auth/
��
������ frontend/
��
������ data/
��   ������ raw/
��   ������ staging/
��   ������ seed/
��
������ models/
������ scripts/
������ tests/
������ docs/
```

Do not create large numbers of speculative empty files merely to match this tree.

Create modules when they become necessary.

---

# 23. Development Philosophy

## Prefer domain correctness over UI polish early

Before building a production UI, prove that:

```text
ingredients
�� recipe availability
�� missing ingredients
�� substitutions
�� ranking
```

works correctly.

## Prefer deterministic recommendation first

Do not implement ML-based recommendation during early milestones.

The initial recommendation engine should be explainable and deterministic.

Example ranking signals:

```text
availability
missing ingredient weight
substitution quality
seasoning complexity
cooking difficulty
cooking time
equipment match
ingredient utilization
```

The system should be able to explain why a recipe is recommended.

Example:

```text
All essential ingredients available
20 minutes
Easy
Only 3 seasonings
```

## Avoid premature optimization

Measure before adding complexity.

## Avoid feature creep

Do not add functionality outside the current milestone simply because it would be useful later.

Future-friendly architecture is encouraged.

Premature implementation is not.

---

# 24. Current Milestone �� M0

## M0 Goal

Build and validate the **data model and recommendation engine foundation**.

M0 is intentionally backend-only.

### M0 must include

1. Schema v1.
2. Ingredient Ontology v1.
3. Approximately 20�C30 realistic test recipes.
4. Chinese dishes should form the majority.
5. Include several international recipes to verify that the model is cuisine-agnostic.
6. Ingredient roles:

   * CORE
   * REQUIRED
   * SEASONING
   * OPTIONAL
   * GARNISH
7. Basic substitution relationships.
8. Basic equipment requirements.
9. Seasoning profiles.
10. Deterministic recommendation engine.
11. `Can Cook Now` classification.
12. `Add a Few Ingredients` classification.
13. Ranking by:

    * missing ingredient importance
    * seasoning complexity
    * difficulty
    * time
    * equipment
14. Unit tests covering the core recommendation rules.
15. Seed data that is easy to inspect and modify.

---

# 25. M0 Must NOT Include

Unless required purely to validate the domain architecture, do **not** implement:

* production frontend
* image recognition
* user registration
* login
* password reset
* public deployment
* reverse proxy
* full recipe scraping
* thousands of imported recipes
* recommendation ML
* LLM runtime
* mobile app
* detailed inventory management
* expiry tracking
* shopping-list product integrations
* social features

Do not silently expand M0.

---

# 26. M0 Test Scenarios

The recommendation engine should be tested against scenarios such as:

## Scenario A �� exact availability

User has:

```text
tomato
egg
```

and appropriate basic seasonings.

Tomato scrambled eggs should appear in:

```text
Can Cook Now
```

---

## Scenario B �� missing one important ingredient

User has:

```text
beef
potato
onion
```

A curry recipe requiring curry roux should appear under:

```text
Add a Few Ingredients
```

with:

```text
missing:
- curry_roux
```

---

## Scenario C �� optional garnish missing

User has everything except chopped scallion.

The recipe must remain:

```text
Can Cook Now
```

if scallion is only `GARNISH` or `OPTIONAL`.

---

## Scenario D �� substitution

Recipe requires:

```text
guanciale
```

User has:

```text
pancetta
```

If the substitution is configured as acceptable/good, the recipe may remain:

```text
Can Cook Now
```

with substitution metadata included in the result.

---

## Scenario E �� seasoning profile

User selects:

```text
WELL_STOCKED
```

Common configured seasonings should not incorrectly move recipes into the missing-ingredient group.

---

## Scenario F �� minimal seasoning preference

Two technically available recipes exist.

Recipe A:

```text
4 seasonings
```

Recipe B:

```text
10 seasonings
```

When `MINIMAL` seasoning preference is selected, Recipe A should rank higher without necessarily removing Recipe B.

---

## Scenario G �� equipment

Recipe requires an oven.

User has no oven and no valid alternative.

It must not be classified as directly cookable.

If an air-fryer alternative is explicitly supported and the user owns one, availability may be restored.

---

# 27. Expected Milestone Sequence

Current intended sequence:

```text
M0 �� Domain schema + ontology + recommendation engine

M1 �� Recipe ingestion pipeline and larger recipe database

M2 �� Local ingredient vision recognition

M3 �� Web user interface and interactive cooking session

M4 �� Authentication and persistent user settings

M5 �� Raspberry Pi production deployment and hyatin.com/cook integration
```

Milestones may be adjusted when evidence requires it, but changes should be deliberate.

---

# 28. Future M1 Direction

M1 should establish a scalable ingestion pipeline.

Target flow:

```text
source
�� importer
�� raw
�� staging
�� normalize
�� ingredient mapping
�� dish deduplication
�� validation
�� publish
```

Chinese recipes should be prioritized.

The database must eventually support broad global coverage without schema changes.

External data must preserve source/license metadata.

---

# 29. Future Web Experience

The eventual interaction should remain simple even if the backend is sophisticated.

Expected main flow:

```text
Take/upload photo
        ��
Confirm ingredients
        ��
Adjust filters
        ��
See recommendations
```

Primary recommendation sections:

```text
? Can Cook Now

?? Add a Few Ingredients
```

Useful filters/preferences may include:

```text
Seasonings
- well stocked
- basic
- use fewer seasonings
- custom

Difficulty
- easy
- normal
- any

Cooking time
- ��15 min
- ��30 min
- ��60 min
- unlimited

Equipment

Dietary restrictions

Cuisine
```

Do not overwhelm the initial interface with every possible filter.

---

# 30. Coding Rules for Codex

Before making significant changes:

1. Read this `AGENTS.md`.
2. Inspect the existing repository.
3. Understand the current milestone.
4. Avoid implementing future milestones prematurely.
5. Prefer modifying the existing architecture over creating duplicate systems.
6. Keep domain logic independent from HTTP/API concerns.
7. Keep recommendation logic independently testable.
8. Keep external recipe schemas isolated inside importers/staging.
9. Use canonical IDs rather than display names for domain relationships.
10. Add or update tests when changing recommendation semantics.

When a design decision conflicts with this file:

* do not silently ignore the conflict
* explain the conflict
* propose the smallest justified change
* update documentation if the architectural decision is intentionally changed

---

# 31. Definition of Success

CookWhat should eventually allow a user to:

> Photograph or enter ingredients, correct the detected list, combine them with saved staple ingredients and kitchen settings, then receive explainable recommendations for both recipes that can be cooked immediately and recipes that become possible after adding a small number of ingredients.

The system should:

* prioritize Chinese cuisine coverage
* include common global cuisine
* remain easy to expand through backend data ingestion
* run on Raspberry Pi 5
* avoid ongoing token/API costs
* preserve user control over AI recognition
* avoid unnecessary persistent tracking
* remain modular enough to integrate into `hyatin.com/cook` without merging the CookWhat codebase into the main website repository

---

# 32. Immediate Instruction to Codex

The current task is Product Delivery Sprint 01, Phase A. See
docs/recovery/PRODUCT_SPRINT_01.md for active scope and SPRINT_01_PROGRESS.md for the handoff.
