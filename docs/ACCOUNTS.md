# Account system and transactional email (CookWhat 1.3.10)

[Back to overview](../README.md)

The 1.3.10 maintenance release completes the account flows that were left
unfinished at 1.3.9: public registration entry points, email-code account
verification, forgotten-password reset with session revocation, and
transactional email through Brevo SMTP Relay. It reuses the existing account
system and does not introduce a second one.

Transactional email is **Mainweb-wide shared infrastructure**, not a
CookWhat-only feature: it lives in the Mainweb tree (`src/lib/site-mail*.ts`,
`src/lib/email-store.ts`), reads a single server-side mail configuration, and
uses the **Hyatin** brand for every account verification and password reset
message so other hyatin.com subprojects can reuse the same mail path.

## Single account system

```
Browser ──▶ Mainweb (Next.js, hyatin.com)
              │  src/lib/site-auth.ts  — Supabase Auth bridge, cookies, account API
              │  src/lib/email-store.ts — verification codes + persistent limits (local SQLite)
              │  src/lib/site-mail.ts   — Brevo SMTP client + bounded send queue
              ▼
           Supabase Auth (auth.users, sessions)   ← the only account identity store
              ▲
              │ HMAC identity assertion  x-cookwhat-site-identity
           CookWhat API (FastAPI) — shadow account row (uuid = Supabase subject),
              └ users.sqlite: accounts, sessions, cookwhat_kitchens, cookwhat_favorites
```

* `CookWhat`'s own username/password store (`IdentityStore` local mode) stays
  disabled in production (`site_mode`); the production stack has always used
  Supabase as the authority and bridged it into CookWhat with a signed,
  short-lived identity assertion.
* Kitchens, favorites and the shadow account rows keep the same account
  UUIDs, so existing user data is fully compatible. **No `users.sqlite`
  migration is needed** for 1.3.10; the database schema (`user_version = 1`
  plus the idempotent application tables) is untouched.
* Mainweb exposes the account actions under `/cook/api/v1/account/<action>`;
  the Next.js proxy intercepts the local-auth actions
  (`login`, `register`, `logout`, `session`, `verify-register`,
  `resend-code`, `forgot-password`, `reset-password`) and routes them to
  `siteAuth`, so there is one consistent account surface for both apps.

## Registration and email verification

1. `POST /cook/api/v1/account/register` with
   `{username: email, password, password_confirm}` (password ≥ 12 chars).
2. The server validates input, enforces rate limits and email quotas, and
   issues a 6-digit code (`crypto.randomInt`, stored only as an HMAC-SHA256
   digest) emailed through Brevo. Reply is
   `202 {confirmation_pending: true, resend_after: 60}`. **Register never
   creates or modifies Supabase users or credentials** — the submitted
   password is checked for the form confirmation only and is not persisted.
3. An address that already has a confirmed account receives a uniform `202`
   reply; the mailbox owner gets an "already registered" notice instead of a
   code, and nothing is modified. This keeps the API from revealing whether
   an email is registered.
4. `POST .../verify-register` with
   `{username, code, password, password_confirm}` consumes the code
   atomically and, in the same verifying request, sets the account password:
   it creates the confirmed Supabase user (`email_confirm: true`) or, for a
   pre-existing unconfirmed account, updates password + confirmation
   together. Concurrent verifications race on the single-use code
   consumption, so exactly one request can set credentials. For an already
   confirmed account the endpoint returns `409 already_verified` and never
   touches the password. The UI collects/pre-fills the password on the
   verify screen and then returns to sign-in.
5. Resending a registration code only issues a new code (superseding the old
   one); it never changes credentials.
6. Unverified accounts cannot log in: sign-in returns
   `403 email_not_verified` (Supabase rejects unconfirmed credentials, and
   the API maps that to a distinct, actionable error only when the password
   is already correct). Because a password is only ever attached to an
   account in the request that successfully consumed the mailbox code, a
   concurrent or repeated registration for the same address cannot overwrite
   pending or confirmed credentials.
7. While public registration is closed (`SITE_AUTH_ALLOW_SIGNUP=0`), the
   register entry is hidden and `register`, `verify-register` and
   registration-purpose `resend-code` return `403 registration_closed`;
   existing-account login, logout, forgot/reset password and anonymous recipe
   features keep working.

## Login, session, logout

Unchanged from the 1.3.9 stack: Supabase password sign-in sets the
`__Host-hyatin_access` / `__Host-hyatin_refresh` cookies (HttpOnly, Secure,
SameSite=Lax, path `/`, 7-day max age); the access token is validated on
every request and bridged to CookWhat. Logout revokes the Supabase session
and clears the cookies. Login now also records persistent per-IP and
per-email rate limits (see below).

## Password reset

1. `POST .../forgot-password` with `{username}` always replies
   `202 {sent: true, resend_after: 60}` — registered or not — so the
   endpoint cannot be used to enumerate accounts. Only a confirmed account
   receives a reset code by email.
2. `POST .../reset-password` with
   `{username, code, password, password_confirm}` consumes the reset code
   atomically and updates the password through the Supabase admin API.
   Changing the password there revokes the account's existing Supabase
   sessions, so old sessions stop working immediately and the old password
   is rejected; kitchen and favorites remain attached to the same account.

## Verification code mechanics

| Property | Implementation |
|---|---|
| Code | 6-digit decimal, `crypto.randomInt(0, 1_000_000)` (CSPRNG) |
| Storage | HMAC-SHA256 digest only: `HMAC(SITE_EMAIL_SECRET, "cookwhat:email:v1:<purpose>:<email>:<code>")`; no plaintext code is stored |
| Binding | `purpose` (`register` / `reset`) + normalised email; purposes never cross-verify |
| Validity | 10 minutes (`expires_at`) |
| Resend interval | 60 seconds (persistent gate per purpose+email) |
| Attempts | 5 per code; after that the code is locked (`too_many_attempts`) and cannot be used even with the correct code |
| One-time use | Consumed codes/superseded codes/expired codes are never accepted again |
| Supersede | Issuing a new code marks the previous active code `superseded` in the same transaction, so an old code dies immediately on resend |
| Atomicity | Verify + consume runs in one `BEGIN IMMEDIATE` SQLite transaction; concurrent requests can consume a code at most once |
| Cleanup | Expired codes are invalidated on use and rows older than one day are purged; rate/mail events older than two days are pruned |

The minimum 60-second gap and per-endpoint persistent counters also mean that
refreshing the page, re-requesting a code, or restarting the service does not
reset the attempt budget.

An abandoned registration leaves no Supabase account under the current flow
(only an expiring local code record). Legacy unconfirmed accounts created by
earlier builds cannot sign in; verifying such an address sets its password
and confirmation together at the verify step. Expired, superseded and locked
verification records, together with old mail/rate events, are purged
automatically without touching existing accounts.

## Email delivery — Brevo SMTP Relay

* Provider: Brevo Free SMTP Relay (`smtp-relay.brevo.com:587`), fixed for
  this release. No self-hosted mail server and no paid tier. The Brevo SMTP
  IP allowlist is deliberately **not** enabled unless the Pi is confirmed to
  have a stable public egress IP (the Pi sits behind a home connection and
  the Cloudflare Tunnel, so its egress IP is not guaranteed static).
* Transport (`src/lib/site-mail.ts`): explicit `STARTTLS` upgrade with
  certificate verification (`rejectUnauthorized: true`, TLS ≥ 1.2). If the
  server does not advertise STARTTLS, or the certificate does not verify,
  the send fails — there is no plaintext fallback and no downgrade.
* Format: `multipart/alternative` with UTF-8 text/plain and a small styled
  HTML part, RFC 2047 encoded headers, `Auto-Submitted: auto-generated`.
  All messages use the Hyatin brand (`From: Hyatin <noreply@hyatin.com>`);
  they only carry the code and necessary instructions and never include
  passwords, photos or kitchen data. The application adds no tracking
  pixels, tracking links or marketing content of its own. **Brevo, as the
  mail service provider, performs anonymous email open/click statistics**
  (Brevo console setting "Anonymous email tracking = Yes", set by the
  owner; the free SMTP Relay scheme is kept, no paid plan and no API
  migration). Brevo injects an anonymous 1×1 tracking pixel into the HTML
  part of delivered messages, so emails are not tracking-free at the
  provider level and must not be described as completely untracked.
* Language: zh or en chosen from the user's current UI language (`?locale=`),
  for both verification and reset emails.
* Queue: one bounded in-process worker (concurrency 1, max 40 pending),
  per-attempt timeout 12 s, one retry with a 1 s delay, and an expiry check
  before every attempt so a code that has already expired is not sent. The
  request returns after at most 1.5 s of waiting; an immediate failure
  surfaces as `502 mail_failed`, otherwise the send continues in the
  background without blocking the service.
* Failure policy: when the mail service is unavailable, registration is
  **not** bypassed (`503 mail_unavailable` / `502 mail_failed`); existing
  accounts can still sign in and anonymous recipe features keep working.
* Configuration (server-side environment only, never committed):

| Variable | Purpose |
|---|---|
| `SMTP_HOST` | `smtp-relay.brevo.com` |
| `SMTP_PORT` | `587` |
| `SMTP_USERNAME` | Brevo SMTP login |
| `SMTP_PASSWORD` | Brevo SMTP key |
| `MAIL_FROM` | `noreply@hyatin.com` |
| `MAIL_FROM_NAME` | `Hyatin` (site-wide brand; future subprojects reuse it) |
| `SITE_EMAIL_SECRET` | independent server secret (≥ 32 chars) for code HMAC |
| `SITE_AUTH_DATA_DIR` | local data directory for `site-email.sqlite` (default `/home/hyatin/Mainweb/data`) |
| `MAIL_SITE_DAILY_LIMIT` | optional site daily cap, defaults to 250 (leave ≥ 50 below the Brevo plan quota) |
| `SMTP_TLS_CA_FILE` | test-only extra CA file; unset in production |

## Rate limits and abuse controls

Email sending quotas (persistent counters in `mail_events`):

| Subject | Limit |
|---|---|
| Single email | 5 / hour |
| Single email | 10 / day |
| Single IP | 20 / hour |
| Whole site | 250 / day (default; keep ≥ 50 below the Brevo plan quota — lower `MAIL_SITE_DAILY_LIMIT` if the plan quota is lower) |

Endpoint rate limits (persistent fixed-window buckets in `rate_events`):

| Endpoint | Limits |
|---|---|
| `register` | 10 / hour / IP; 5 / hour / email |
| `login` | 60 / 10 min / IP; 10 / 10 min / email |
| `verify-register` | 30 / hour / IP; 15 / hour / email |
| `reset-password` | 30 / hour / IP; 15 / hour / email |
| `resend-code` | 20 / hour / IP; 10 / hour / email |
| `forgot-password` | 20 / hour / IP; 10 / hour / email |
| code resend/send | 1 / 60 s / email (shared gate for register and reset) |

All buckets live in the local SQLite store, so they survive process
restarts. Other controls: CSRF `Origin` + `X-CookWhat-CSRF` check on every
write (existing), uniform responses for register/forgot to prevent account
enumeration, wrong-attempt lockout per code, and one-time code consumption
to prevent replay.

### Trusted client IP

The Mainweb server binds to loopback and is reached only through the
Cloudflare Tunnel; the Cloudflare edge overwrites `CF-Connecting-IP`, which
is the only client-IP header the API reads (validated with `net.isIP`).
`X-Forwarded-For` / `X-Real-IP` are never trusted. Requests without the
Cloudflare header (local development/tests) fall back to a single `local`
bucket.

## Monthly SMTP health check

`hyatin-smtp-healthcheck.service` (systemd `Type=oneshot`, User=hyatin) runs
via `hyatin-smtp-healthcheck.timer` on the 1st of each month at 09:00
Europe/Amsterdam (`Persistent=true`, so a run missed while the Pi is off is
caught up at boot). It reuses the production Mainweb mail module and
`/opt/mainweb/.../.env.local` credentials directly (no second copy of the
key), sends a fixed message to `weiyanj.nl@gmail.com` with the subject
`Hyatin — Monthly SMTP Health Check`, counts against the site daily mail
quota, logs the SMTP acceptance result to the systemd journal, retries at
most once with a 12 s per-attempt timeout, and refuses to send again within
24 hours unless invoked with `--force`. Besides verifying the SMTP path, the
monthly send keeps the Brevo SMTP key active (unused keys expire after 90
days). See `OPERATIONS.md` for commands, log viewing, disabling and key
rotation.

## Public entry, redirects and cookies (1.3.10)

The canonical application page is `https://hyatin.com/cookwhat` (canonical
`<link>` and `Link: rel=canonical` header are injected by the Mainweb proxy;
`/sitemap.xml` lists `/cookwhat` and `/projects/cookwhat`). Legacy page
entries `/cook`, `/Cook`, `/CookWhat` and other case variants return **308**
to `/cookwhat` with query string and sub-path preserved. Backend API paths
(`/cook/api/v1/...`) and static assets (`/cook/static/...`) are **not**
redirected, so the app served at `/cookwhat` keeps loading its assets and
calling the same account/vision endpoints; no backend migration was needed.
Session cookies keep `Path=/` with the `__Host-` prefix and work identically
under `/cookwhat`; the vision session cookie remains scoped to its existing
`/cook/api/v1/vision` path. `/projects/cookwhat` is unchanged.

## Local data stores

New local file (created on first use, directory 0700, file 0600):
`$SITE_AUTH_DATA_DIR/site-email.sqlite` with tables:

* `email_codes` — purpose, email, HMAC digest, attempts, timestamps, status
  (`active` / `consumed` / `superseded` / `expired` / `locked`);
* `mail_events` — email-quota accounting;
* `rate_events` — persistent rate-limit buckets.

No schema migration is applied: the `users.sqlite` schema version stays
unchanged and `users.sqlite` remains owned by the `cookwhat` service user.
"Schema unchanged" is not "never written": during account acceptance the
authenticated test account exercised the normal application paths, which
wrote the usual data rows into `users.sqlite` — a shadow account row
(`supabase:<uuid>`), kitchen settings and a favorite. The Supabase test
identity was deleted afterwards; the exact test UUID could not be recovered
from the test records, so per the "retain rather than guess" rule the
orphan shadow rows remain in `users.sqlite`. Existing real user rows were
not modified. The owner then ran a read-only `PRAGMA integrity_check` and `PRAGMA foreign_key_check` as the CookWhat service user on 18 December 2026: `ok` and no foreign-key violations, respectively. No test-account rows were deleted without a confirmed UUID.

## UI

New views in `backend/app/web/index.html` and `static/account.js`
(reusing the existing look, dark mode, responsive layout and zh/en
toggling): registration entry on the sign-in page and account nav, register
page with email + password + confirm password, email-code verification with
a resend countdown, forgot-password and reset-password pages, success and
error messages (mail failure, wrong code, expired code, rate limits), and a
short privacy note naming Brevo as the transactional email processor and
Supabase Auth for credentials.

The final source-only privacy-notice amendment in `9d8b40f` is not present in the accepted 1.3.10 production frontend. See [maintenance review](MAINTENANCE_1_3_10.md) for this difference and pending security review.

## Rollback

* Mainweb side: restore `.next` from the pre-deploy snapshot and remove the
  added env variables; the SQLite email store may be left on disk (unused)
  or removed.
* CookWhat side: point `cookwhat-v1.service.d/98-vision-mvp.conf` back to
  the previous release directory (saved by the deploy script in
  `$release/.previous-systemd/web.conf`) and restart
  `cookwhat-v1.service`. `users.sqlite` has no 1.3.10 schema migration; normal business writes occurred during acceptance; the
  pre-change backup remains under `/var/lib/cookwhat/backups`.
* No data migration has been applied, so rollback is purely a code switch.
