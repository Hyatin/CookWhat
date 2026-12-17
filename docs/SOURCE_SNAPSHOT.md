# Source snapshot verification — 1.3.9

[Back to overview](../README.md)

## Source import

The maintainer uploaded commit `513e0888438f75968cbc81e9e4058353a09a602f` as a selected snapshot from the Pi working directory, on top of the documentation commit. It added 273 files and modified 14. It intentionally excluded private photos, large training artifacts, database snapshots, model weights, and raw historical Git objects.

The source is not a byte-for-byte reconstruction of the installed bundle. The release builder uses a frozen base plus archived fitted heads, calibration evidence and acceptance fixtures. The deployment script requires a verified release package. Some ingress configuration files and generated data manifests are not in the snapshot. Do not treat this repository alone as a full production installer.

## Verification performed during repository integration

| Check | Result |
| --- | --- |
| Uploaded files read back | 361 / 361 |
| Python AST syntax parse | 274 / 274 |
| JSON parse | 36 / 36 |
| TOML parse | 1 / 1 |
| Shell syntax (`bash -n`) | 13 / 13 |
| JS/MJS syntax (`node --check`) | 4 / 4 |
| Common key format scan | No matches in uploaded source files; not exhaustive |
| Existing synthetic presence-policy tests | 18 / 18 passed via direct test-function invocation with temporary directory fixtures |
| Complete pytest suite | Not run: this review environment lacks pytest, SQLAlchemy, ONNX Runtime and other required dependencies |
| Full production inference/installation | Not run; private artifacts and official deployment environment required |

The focused tests exercise crop order, multi-view voting, deduplication, negative/distractor handling, candidate ranking and Beta opt-in/opt-out behavior using synthetic embeddings rather than real model execution. No GPU work, data acquisition or production deployment was initiated.

Package metadata was aligned to 1.3.9; the versioned release builder remains the authoritative product assembly procedure. The original source snapshot's UI version string is overridden at bundle build time. Existing code behavior was otherwise preserved.

No source scan can guarantee that code or repository history is safe for public disclosure. The repository remains private, and third-party source and data redistribution rights require separate review.
