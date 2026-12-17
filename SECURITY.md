# Security and privacy

CookWhat is an ingredient suggestion and recipe discovery tool. Production photo recognition runs on the maintainer's self-hosted Raspberry Pi worker rather than requiring a cloud VLM per request. Images travel over HTTPS to the server through the public web ingress; this is server-side edge inference, not on-client inference. The system does not intentionally forward photos to an external AI inference API. The final release reports describe bounded uploads, user/task isolation, swap/core-dump protections on the photo processing path, user confirmation and opt-in feedback. These are documented acceptance findings, not an independent security audit or an absolute guarantee.

## Users

- Confirm visual suggestions and verify ingredients against actual packaging when uncertain.
- Do not use the visual model to certify allergen absence, food safety or edibility.
- Only share photos you are authorized to upload.
- Feedback is optional; the archived project reports describe feedback recording ingredient IDs, actions and model version rather than retaining photos by default.

## Public repository boundary

This project does not intentionally publish production credentials, private network addresses, user records, unrestricted raw datasets, or proprietary/restricted third-party weights. Third-party license obligations and data-source permissions must be reviewed before redistribution. The imported source snapshot and repository history have not undergone an exhaustive public-disclosure or dependency audit. A limited common key-format scan found no matches in the uploaded source files, but this cannot prove absence of secrets. Host-specific scripts and third-party material remain subject to review. Keep the repository private unless a separate sanitized disclosure review approves publication.

## Reporting

For a security issue, contact the maintainer privately through an appropriate GitHub contact channel. Do not post passwords, tokens, user identifiers, private images or exploitable details in public issues. No formal response-time SLA is asserted.
