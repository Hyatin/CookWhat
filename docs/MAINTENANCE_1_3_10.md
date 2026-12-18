# 1.3.10 maintenance checkpoint — 18 December 2026

[Project overview](../README.md) · [Account system](ACCOUNTS.md) · [Deployment](DEPLOYMENT.md) · [Security](../SECURITY.md)

## Release and source boundary

- Canonical public application: https://hyatin.com/cookwhat. Legacy page routes redirect; existing API/static contracts remain.
- Reported deployed application: 1.3.10, assembled from acceptance revision `6f0dde4`. Production vision remains the independently deployed 1.3.9 Beta worker (52 standard + 185 Beta classes). The 1.3.9 performance numbers are historical, not a new speed benchmark.
- Final owner-pushed source checkpoint: [9d8b40f](https://github.com/Hyatin/CookWhat/commit/9d8b40f). The related [Mainweb checkpoint](https://github.com/Hyatin/Mainweb/commit/8b51ecb) is a source/operations record, not an exact checkout of the production snapshot. Mainweb integration files are archived under [deploy/mainweb/accounts-1.3.10](../deploy/mainweb/accounts-1.3.10/).
- The final source-only account privacy-notice amendment is not in the accepted production frontend; schedule it with the next safe account maintenance release.
- Model weights, recommendation logic and recipe data were not changed. AI research schedulers remain disabled.

## Acceptance evidence and repository review

| Evidence | Result / scope |
| --- | --- |
| Public account-flow acceptance | 43/43 reported by deployment operator, real inbox + browser |
| CookWhat regression tests | 84 passed, reported by deployment operator |
| Real transactional SMTP | Initial health-check email receipt confirmed by owner; DKIM and DMARC pass reported |
| Monthly timer | Enabled according to installation output; first real send accepted and delivered |
| Production user SQLite | Owner's read-only check on 18 Dec: integrity `ok`; zero foreign-key violations |
| Git sync | Both source checkpoints independently verified against remote main before documentation updates |
| Common credential-format scan | 31 changed CookWhat text files versus the previous documentation baseline inspected; no common SMTP/API token, JWT, GitHub token or private-key signatures detected in that narrow scan. This is not exhaustive history or dependency scanning. |

No new production inference benchmark or end-to-end account test was independently run during this GitHub documentation review. The operator reported broader acceptance and history scanning. No production service, database, model or scheduler was changed in the documentation review.

## Remaining maintenance items

- **Account registration concurrency review:** source review identified a security-sensitive ordering issue between changing pending registration credentials and confirming email ownership. Normal acceptance does not establish safety against concurrent registration/verification. Review and test that boundary before considering account security finalized; keep this independent of AI development. The maintainer has been notified. Do not equate reported test success with an independent security audit.
- Unidentified test-account shadow rows were retained because the full UUID could not be established. Do not guess or delete based on kitchen settings. The owner confirmed database integrity.
- Brevo may inject anonymous provider-level tracking; the application does not add tracking. Free SMTP scheme retained.
- Source/production snapshots and secrets are separate; keep these repositories private and preserve archived rollback assets. Do not treat source checkout as a full production deployment image.

## Maintenance strategy

Keep the public app running, with manual recipe recommendations usable if vision is unavailable. Use targeted security and defect fixes; do not restart bulk data acquisition, background model fitting or class expansion as part of this account patch.
