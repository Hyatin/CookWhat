# Project milestones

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
| 1.4.2 (22 December 2026) — UI / Design System Integration | Vendored Hyatin Design System v1.0.0 public tokens from Mainweb commit `1a82a43`; bundled Geist and Geist Mono (SIL OFL); unified app shell, typography, spacing, 10px controls, 14px cards/panels, buttons, filters, recipe cards/dialog and account views across light/dark/system themes, en/zh locales and 320–1440px viewports; preserved Mainweb-compatible `theme`/`locale` storage keys. No recommendation, matching, API, database, recipe data or background-task changes |

1.3.6 and 1.3.8 were candidate packages in the reported development history; they are not counted as public deployment milestones here. The first development phase ended after archive verification and storage maintenance.
