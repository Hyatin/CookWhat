# Project milestones

## 1.4.3 RC1 · Unreleased

Review of 51 unanchored variants keeps 12 corrected recipes active and quarantines 39 while retaining all IDs. Added unit normalization, private image filtering, read-only release checks, a scoped rollback and incremental tests. No production change.

## Unreleased · 1.4.2 maintenance candidate

Restored the Phase II Web implementation, design tokens, fonts and illustration fallbacks. Corrected session overrides, visible-group pagination, kitchen update races, logout cleanup and large ID errors. Added public asset caching, batched favorite lookups and an isolated release build. No catalog, account schema or model migration.

The entries below describe reported product releases; they are not a complete list of Git tags. A selected 1.3.9-era source snapshot has been integrated with these technical documents.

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
