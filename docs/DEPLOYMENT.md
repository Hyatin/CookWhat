# Deployment and reproducibility

For 1.4.3 RC1 use the [release checklist](RELEASE-1.4.3.md). The 1.4.2 instructions below are historical.

## 1.4.2 Web candidate

Use Python 3.13 on the Pi. Build from the reviewed commit. Create the virtual environment outside the immutable release. The Web service uses HTTPX over a Unix socket. It does not need the legacy worker PYTHONPATH, Pillow, NumPy or model files.

```bash
revision=7497385
deploy/build-web.sh "$OUT" "$revision"
(cd "$OUT" && sha256sum --quiet -c SHA256SUMS)
python3 -m venv "$WEB_ENV"
"$WEB_ENV/bin/python" -m pip install --only-binary=:all: -r "$OUT/deploy/web-1.4.2.txt"
"$WEB_ENV/bin/python" -m pip check
python3 scripts/check_frozen_catalog.py "$CATALOG"
```

Set OUT to a new directory, WEB_ENV to a dedicated environment and CATALOG to the authorized frozen snapshot. Record wheel hashes in the private release store before promotion. Attach only approved public photos inside `backend/app/web/static/dishes` via a read-only mount or verified copy. Keep private assets outside static. Without photos the UI falls back to category illustrations. Preserve the existing identity bridge, gateway socket, version, feedback, owner and private image settings through protected service configuration. See [example](../deploy/web.env.example). Never source production settings in tests.

For isolated startup from the package directory use the following command in a clean shell. Run `deploy/verify-web.sh 8196` from the checkout in a second shell.

```bash
COOKWHAT_RECIPE_DB="$CATALOG" COOKWHAT_PUBLIC=1 COOKWHAT_BASE_PATH=/cook \
  "$WEB_ENV/bin/python" -m uvicorn backend.app.web.app:app --host 127.0.0.1 --port 8196 --workers 1 --no-access-log
```

Before any approved cutover verify the live catalog hash, user DB integrity and a restorable backup under the service account. Compare the effective unit and all drop-ins. Preserve the old directory, ExecStart, PYTHONPATH and settings. Stage a single higher-precedence Web override with the new WorkingDirectory and interpreter, clearing the obsolete PYTHONPATH. Keep the existing port, single worker, HTTP flags and resource limits. Do not apply historical unit templates directly. Reload systemd and restart only cookwhat-v1 after owner approval. Check health, public assets, authenticated kitchen, favorites and the 52+185 Vision status. If any gate fails, withdraw only the new override, reload, restart the previous Web unit and repeat those checks. This candidate has no data migration. Do not roll back live user writes. Restore a verified backup separately only for confirmed corruption.

## Historical setup and releases

[Back to overview](../README.md)

## Local source inspection and core setup

The selected 1.3.9-era snapshot plus the 1.3.10 maintenance increment contain the application, recommendation, vision and research code. The pyproject requires Python 3.11+ and defines core dependencies plus web, vision-gateway, vision-worker, vision research and dev extras. For the model-independent core source on a POSIX shell:

```bash
python3 -m venv .venv
.venv/bin/pip install "sqlalchemy>=2,<3" "pydantic>=2,<3" "pytest>=8"
.venv/bin/python -m pytest -v
.venv/bin/python scripts/demo_recommend.py --locale en tomato egg
```

The historical M1 report recorded 113 passing tests. The full current pytest suite requires additional dependencies, fixture manifests, and in some cases archived assets. These setup commands and the complete suite were not rerun here. The repository integration directly executed 18 existing synthetic candidate-policy test functions with temporary fixtures; see [source verification](SOURCE_SNAPSHOT.md). To run those tests normally with the dependencies installed, use `python -m pytest tests/vision/test_presence_policy.py -v`. The web/vision-worker dependency groups are listed in [pyproject.toml](../pyproject.toml); check the archived lock/environment for the production versions.

For the original ingestion commands and structure, see [M1 README](M1-README.md). The source synchronization command may download external data; review the source manifest and license before using it.

## Production 1.3.9

The production stack is a separately maintained Mainweb frontend and CookWhat API/vision service on a Raspberry Pi 5. The historical public route was `/cook`; since 1.3.10 the canonical entry is [hyatin.com/cookwhat](https://hyatin.com/cookwhat). Releases use versioned bundles, checksum verification, isolated startup checks, privacy restrictions, browser acceptance and automatic rollback on failure.

The 1.3.9 package preserved the previous stable 1.3.7 rollback configuration. After release, research schedulers on Windows and Pi were disabled and the training workstation was no longer required for serving.

## Production 1.3.10 (account maintenance)

1.3.10 is a maintenance patch over the 1.3.9 production bundle. It changes
only the CookWhat web frontend (account views/scripts) and the Mainweb
account API; the vision model, recommendation engine and recipe database
are untouched, and no `users.sqlite` schema migration is required (the
schema is unchanged; normal application writes such as shadow accounts,
kitchens and favorites continue to apply as usual).

* CookWhat release: new directory `1.3.10-<sha7>-<digest12>` assembled from
  the 1.3.9 release with the updated `backend/app/web/{index.html,static/*}`;
  the `cookwhat-v1.service` drop-in is repointed and the previous drop-in is
  saved in the release's `.previous-systemd/` for rollback.
* Mainweb: add the email/verification modules (`src/lib/email-store.ts`,
  `site-mail.ts`, `site-mail-templates.ts`), extend `site-auth.ts` and the
  `/cook` proxy account routes, and configure the SMTP/site environment in
  the server-side `.env.local`. See [ACCOUNTS.md](ACCOUNTS.md).
* Before changing anything, take a fresh backup of
  `/var/lib/cookwhat/users.sqlite` (the existing daily backup unit writes to
  `/var/lib/cookwhat/backups`); the 1.3.10 code is applied only after that
  snapshot succeeds.
* Rollback: restore the saved systemd drop-in (or copy the pre-deploy
  `.next` snapshot) and restart the service. Because no user database
  schema changed, rollback is a pure code/config switch; the local email
  store file can remain on disk unused.
* Registration credential-race fix (same release): Mainweb
  `src/lib/site-auth.ts` register now only validates and issues codes; the
  password is set exclusively in `verify-register` after atomic code
  consumption (already-confirmed accounts return `409 already_verified` and
  are never rewritten). CookWhat verify view adds password + confirm fields.
  During deployment/acceptance, keep `SITE_AUTH_ALLOW_SIGNUP=0` (register,
  verify-register and registration resend return `403 registration_closed`;
  existing login/reset and anonymous features stay up), then re-enable after
  acceptance. The deferred in-app email-privacy note is included in the same
  frontend release.
* Route normalization (same release): canonical app entry `/cookwhat` is
  served by the Mainweb proxy; `/cook`, `/Cook`, `/CookWhat` and case
  variants 308-redirect to `/cookwhat` (query/sub-path kept); `/cook/api/v1`
  and `/cook/static` stay untouched. Implemented in Mainweb
  (`src/lib/cook-proxy.ts`, `src/app/cookwhat/[[...path]]/route.ts`,
  `src/proxy.ts` middleware, canonical header injection, sitemap). No
  CookWhat backend change and no Cloudflare Tunnel change were required.

The owner subsequently ran a read-only production user database check on 18 December 2026: `PRAGMA integrity_check` returned `ok`, and `PRAGMA foreign_key_check` returned no violations. The unidentifiable, inactive test-account shadow rows were deliberately retained rather than risk deleting real user data. See [maintenance review](MAINTENANCE_1_3_10.md).

## Restore / reproduce later

The maintainer's private archive retains the exact production code, model weights, feature cache, training evidence, environment descriptions, task definitions, manifests and checksums. Archive packages passed SHA-256 readback and restoration sampling per the final storage report. Production backup restoration was tested on a separate temporary database.

To reproduce the full model:
1. Obtain authorized archive access; verify the manifest hashes and restore to a non-production directory.
2. Use the archived environment, data manifests and exact versioned source inputs; this selected GitHub snapshot is not the complete release bundle.
3. Restore matching classifier heads, encoder, ontology and calibration configuration.
4. Validate in isolation, including input and output contracts, privacy limits, sample regressions and latency.
5. Only then follow the archived version-specific deployment and rollback runbook.

The current repository does not ship the exact frozen release package, model weights, production databases, full fixtures or every ingress configuration file. The historical 1.3.9 release builder used build-time UI version substitution. The 1.3.10 patch updates the UI version, not the underlying vision worker. The final privacy-disclosure source amendment in commit `9d8b40f` was not deployed in the accepted production build, and is retained for a future maintenance patch. Deployment scripts reference host-specific resources and must not be blindly executed on a fresh machine. No production service was changed by the GitHub merge.
