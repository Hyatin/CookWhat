# Security and privacy

CookWhat is an ingredient suggestion and recipe discovery tool. Production photo recognition runs on the local Raspberry Pi worker rather than requiring a cloud VLM per request. The final release reports describe bounded uploads, user/task isolation, swap/core-dump protections on the photo processing path, user confirmation and opt-in feedback. These are documented acceptance findings, not an independent security audit or an absolute guarantee.

## Users

- Confirm visual suggestions and verify ingredients against actual packaging when uncertain.
- Do not use the visual model to certify allergen absence, food safety or edibility.
- Only share photos you are authorized to upload.
- Feedback is optional; the archived project reports describe feedback recording ingredient IDs, actions and model version rather than retaining photos by default.

## Public repository boundary

This project does not intentionally publish production credentials, private network addresses, user records, unrestricted raw datasets, or proprietary/restricted third-party weights. Third-party license obligations and data-source permissions must be reviewed before redistribution. The historical M1 source and history have not been exhaustively audited for public release; do not make the entire repository public solely on the basis of these new documents.

## Reporting

For a security issue, contact the maintainer privately through an appropriate GitHub contact channel. Do not post passwords, tokens, user identifiers, private images or exploitable details in public issues. No formal response-time SLA is asserted.
