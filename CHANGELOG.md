# Project milestones

## 1.4.4 · 1 January 2027

- Added localized recipe introductions with legacy database support. Preserved recipe IDs and the 237-class vision model.
- Accepted translations for 736 recipes. Full bilingual coverage across active variants rose from 2,849 to 3,579 of 26,156 (+730). Six records retain blank ingredient lines from the source.
- Maintainer-reported candidate checks passed with 80 tests passing and two skipped. Bulk translation paused. See the [maintenance patch](docs/recovery/COOKWHAT_1_4_4_PATCH.md).

## 1.4.3 · 27 December 2026

Maintainer-confirmed production release: RC2 Web and data corrections plus RC3 Vision security/compatibility work.

- 26,156 active recipes, 42 quarantined, 26,198 total; 3,631 ingredients and existing IDs preserved. Corrected 12 of 51 unanchored recipes, quarantined 39, normalized 1,523 unit entries and restored 109 evidence-supported ingredient lines across 106 recipes. Retained 12,437 source anomaly review flags.
- Fixed kitchen session/override handling, pagination, logout cleanup and concurrent settings writes; batched detail and favorites queries and improved public asset caching. Added repeatable builds, isolated release verification and rollback.
- 149 business + 7 gateway tests passed; 90.35% measured business-module line coverage. Real-account acceptance and production backup recovery reported passed by the maintainer.
- Upgraded Vision runtime dependencies including Pillow 13.0.0, retaining all model weights, thresholds and 237 classes. 1,495/1,495 encoded views and 63/63 frozen-photo candidate outputs matched; one unused-path medium advisory remains recorded. See [RC3](docs/vision/RC3.md).
- [Final release evidence and rollback](docs/FINAL-1.4.3.md). No catalogue expansion or additional training.

## 1.4.2 · December 2026

Adopted Hyatin Design System v1.0.0. The maintenance audit reconciled deployed Phase II Web source, restored tokens/fonts/illustrations and prepared the fixes released in 1.4.3.

The entries below describe reported product releases; they are not a complete list of Git tags. Earlier source snapshots have been integrated into the audited 1.4.3 release source.

| Release | Highlights |
| --- | --- |
| M0 / M1 (August 2026) | Canonical ingredient schema, deterministic recommendation, recipe ingestion and HowToCook adapter; historical repository baseline |
| 1.2.0 | Expanded catalogue to 2,855 active recipes and 1,181 ingredients; production release with preserved IDs and user storage |
| 1.2.1 | Recommendation recall/ranking, household ingredient combinations, ingredient roles and uncertain allergen handling |
| 1.3.0 | First public local SigLIP 2 Beta, 12 classes |
| 1.3.1 | Improved large-image handling and overlapping crops |
| 1.3.2 | Finer overlapping views to improve refrigerator-scene recall |
| 1.3.3 | 24-class release, incremental classifier expansion |
| 1.3.4 | 44 classes |
| 1.3.5 | 49 classes |
| 1.3.7 | 59 classes, standard and optional experimental tiers |
| 1.3.9 (17 December 2026) | 237 participating classes (52 standard + 185 Beta); default-on Beta, confirmation-first interaction, production acceptance, research paused |
| 1.3.10 (18 December 2026) | Account maintenance: public registration with 6-digit email verification, forgot-password reset with session revocation, persistent rate limits and email quotas, bilingual account UI; transactional mail is now shared Mainweb infrastructure with the Hyatin brand (Brevo SMTP Relay) plus a monthly SMTP health check; canonical app entry moved to /cookwhat with 308 redirects from legacy /cook and case variants (API and static paths unchanged, canonical link + sitemap); security fix: registration credentials are bound to the email-verification step (register no longer writes account credentials; concurrent verify sets password only once) |
| Phase II (19 December 2026) | Production cutover and local health check passed; 26,195 recipe records (2,855 preserved + 23,340 additions (initially owner-only)), 3,631 canonical ingredients, 45.64% real photo coverage and 100% with illustrations, 10.90% bilingual coverage; 48 regression tests and focused API/mobile checks passed. Vision remains at 237 classes; translation planned for January 2027. |
| 1.4.1 (19 December 2026) | Full recipe catalogue available to guests and ordinary accounts for search and recommendations; visible cuisine filters, match/time sorting before pagination, guest kitchen and seasoning persistence with account merge, 8 targeted regression tests and production health check passed. Data and 237 vision classes unchanged. |

1.3.6 and 1.3.8 were candidate packages in the reported development history; they are not counted as public deployment milestones here. The first development phase ended after archive verification and storage maintenance.
