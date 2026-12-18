# Mainweb side of CookWhat 1.3.10 (account maintenance)

These files are the Mainweb (Next.js) half of the 1.3.10 account patch. They
live in the production Mainweb snapshot
(`/opt/mainweb/cookwhat-1.3.0-752085c-562cb6aa4082`) and are archived here
for traceability because that snapshot is not a Git checkout.

| File | Change |
|---|---|
| `lib/site-auth.ts` | account actions: register (email-code flow), verify-register, resend-code, forgot-password, reset-password; persistent login rate limits; `email_not_verified` mapping; trusted client IP via `CF-Connecting-IP`; admin create/confirm/password reset via Supabase service role |
| `lib/email-store.ts` | new: local SQLite store for HMAC-protected verification codes, email quotas and persistent rate-limit buckets (Node 24 `node:sqlite`, no new dependency) |
| `lib/site-mail.ts` | new: STARTTLS-only SMTP client with certificate verification, MIME multipart builder, bounded async queue with timeout/retry/expiry skip |
| `lib/site-mail-templates.ts` | new: Hyatin-branded zh/en verification, reset and "already registered" email templates (text + light HTML) |
| `types/node-sqlite.d.ts` | new: minimal ambient types for `node:sqlite` (@types/node 20 predates it) |
| `app/cook/[[...path]]/route.ts` | proxy: add the four new account actions to `LOCAL_AUTH` and `ACCOUNT_METHODS` |

## Production environment (`/opt/mainweb/cookwhat-1.3.0-752085c-562cb6aa4082/.env.local`, 0600)

```
SITE_EMAIL_SECRET=<64 hex chars, independent server secret>
SITE_AUTH_DATA_DIR=/home/hyatin/Mainweb/data
SMTP_HOST=smtp-relay.brevo.com
SMTP_PORT=587
SMTP_USERNAME=<Brevo SMTP login>
SMTP_PASSWORD=<Brevo SMTP key>
MAIL_FROM=noreply@hyatin.com
MAIL_FROM_NAME=Hyatin
# optional: MAIL_SITE_DAILY_LIMIT=250 (default 250; keep ≥50 below plan quota)
SITE_AUTH_ALLOW_SIGNUP=1
```

`SITE_AUTH_ALLOW_SIGNUP` stays `0` until the Brevo domain authentication and
SMTP key are in place and a real end-to-end email acceptance has passed.

## Deploy / rollback (Mainweb)

```bash
PROD=/opt/mainweb/cookwhat-1.3.0-752085c-562cb6aa4082
cp -a $PROD/.next $PROD/.next.bak-$(date +%Y%m%d-%H%M%S)   # rollback point
# overlay the files above into $PROD/src/... and update $PROD/.env.local
cd $PROD && ./node_modules/.bin/next build
sudo systemctl restart mainweb.service
curl -s https://hyatin.com/cook/api/v1/health
```

Rollback: restore `.next` from the snapshot (and revert `.env.local`),
restart `mainweb.service`. The local email store file can stay on disk
unused; no existing database was migrated.

## Shared mail infrastructure extras

- `scripts/set-smtp-secret.py` (installed at `/home/hyatin/Mainweb/tools/set-smtp-secret.py`):
  hidden-input helper that writes `SMTP_PASSWORD` into the production
  `.env.local` (0600) and enables signup; the key never appears in history,
  argv, logs or git.
- `scripts/smtp-healthcheck.mjs` (installed at
  `scripts/smtp-healthcheck.mjs` in the production Mainweb tree): monthly
  SMTP health check; systemd units and installer live under
  `deploy/smtp_healthcheck/` in the CookWhat repository.

## Route normalization (same release)

Canonical app entry: `/cookwhat`. Legacy `/cook`, `/Cook`, `/CookWhat` and
other case variants 308-redirect to `/cookwhat` preserving query and
sub-path; `/cook/api/v1/...` and `/cook/static/...` remain unredirected.
Files: `lib/cook-proxy.ts` (shared proxy implementation), `app/cook/[[...path]]/route.ts`
and `app/cookwhat/[[...path]]/route.ts` (thin wrappers), `src-proxy.ts`
(Next middleware: redirects + admin auth), `app/sitemap.ts`, updated links in
app/data/locales, `app/api/site-auth/[action]/route.ts` (`/cookwhat#sign-in`).
The proxy injects `<link rel="canonical" href="https://hyatin.com/cookwhat">`
and a `Link` header on the app HTML page.

## Registration credential-race fix (same 1.3.10 patch)

`lib/site-auth.ts`: `register` no longer creates or modifies Supabase
credentials (it only validates and issues the email code); `verify-register`
now requires `{username, code, password, password_confirm}` and creates
(confirmed) or updates (legacy unconfirmed) the account password only after
the code was consumed atomically; an already-confirmed account returns
`409 already_verified` and is never rewritten. With `SITE_AUTH_ALLOW_SIGNUP=0`,
`register`, `verify-register` and registration-purpose `resend-code` return
`403 registration_closed` while existing login/reset/anonymous features stay.
CookWhat verify view gains password + confirmation fields (prefilled from the
register/login flow).
