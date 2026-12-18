# Security and privacy

CookWhat is an ingredient suggestion and recipe discovery tool. Production photo recognition runs on the maintainer's self-hosted Raspberry Pi worker rather than requiring a cloud VLM per request. Images travel over HTTPS to the server through the public web ingress; this is server-side edge inference, not on-client inference. The system does not intentionally forward photos to an external AI inference API. The final release reports describe bounded uploads, user/task isolation, swap/core-dump protections on the photo processing path, user confirmation and opt-in feedback. These are documented acceptance findings, not an independent security audit or an absolute guarantee.

## Users

- Confirm visual suggestions and verify ingredients against actual packaging when uncertain.
- Do not use the visual model to certify allergen absence, food safety or edibility.
- Only share photos you are authorized to upload.
- Feedback is optional; the archived project reports describe feedback recording ingredient IDs, actions and model version rather than retaining photos by default.

## Accounts and transactional email (1.3.10)

Account identity is the existing Supabase Auth project managed through the
Mainweb site-auth bridge; CookWhat does not maintain a second account store.
Registration and password reset use a 6-digit email code stored only as an
HMAC-SHA256 digest, valid for 10 minutes, single-use within an atomic
transaction, bound to email and purpose, with a 60-second resend interval
and a five-attempt limit. Registration does not create or modify account
credentials: the password is attached to the account only by the verifying
request that atomically consumed the email code, so concurrent or repeated
registration requests cannot overwrite pending or confirmed credentials
(an already-confirmed account is never rewritten by verify-register). Resend, verification, registration and login are
rate limited with persistent local counters (per email, per IP and per
site) that survive service restarts.

Transactional verification and password-reset email is sent through Brevo
SMTP Relay (`smtp-relay.brevo.com:587`) with mandatory STARTTLS and
certificate verification; credentials live only in server-side environment
configuration and are never exposed to the browser, logs or API responses.
Emails contain only the code and necessary instructions — no passwords,
photos or kitchen data. The application adds no tracking pixels, tracking
links or marketing content. Brevo, as the mail service provider, may
perform anonymous email open/click statistics on HTML mail (the owner has
enabled Brevo's anonymous email tracking setting; the free SMTP Relay
scheme is kept) and may inject an anonymous tracking pixel into the HTML
part, so messages are not claimed to be tracking-free at the provider
level. Brevo processes the recipient email address and message content to
deliver these account emails. When
the mail service is unavailable, registration does not bypass email
verification, while existing-account sign-in and anonymous recipe features
remain available. These are documented design and test findings, not an
independent security audit or an absolute guarantee.

## Public repository boundary

This project does not intentionally publish production credentials, private network addresses, user records, unrestricted raw datasets, or proprietary/restricted third-party weights. Third-party license obligations and data-source permissions must be reviewed before redistribution. The imported source snapshot and repository history have not undergone an exhaustive public-disclosure or dependency audit. A limited common key-format scan found no matches in the uploaded source files, but this cannot prove absence of secrets. Host-specific scripts and third-party material remain subject to review. Keep the repository private unless a separate sanitized disclosure review approves publication.

## Reporting

For a security issue, contact the maintainer privately through an appropriate GitHub contact channel. Do not post passwords, tokens, user identifiers, private images or exploitable details in public issues. No formal response-time SLA is asserted.
