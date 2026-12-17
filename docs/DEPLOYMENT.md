# Deployment and reproducibility

[Back to overview](../README.md)

## Run the historical M1 baseline

This repository contains the historical M1 recipe ingestion and recommendation code. Its pyproject requires Python 3.11+ and lists SQLAlchemy and Pydantic, with pytest as a development dependency. From the repository directory on a POSIX shell:

```bash
python3 -m venv .venv
.venv/bin/pip install "sqlalchemy>=2,<3" "pydantic>=2,<3" "pytest>=8"
.venv/bin/python -m pytest -v
.venv/bin/python scripts/demo_recommend.py --locale en tomato egg
```

The original README reported 113 passing M1 tests. These commands have not been rerun as part of this documentation-only update.

For the original ingestion commands and structure, see [M1 README](M1-README.md). The source synchronization command may download external data; review the source manifest and license before using it.

## Production 1.3.9

The production stack is a separately maintained Mainweb frontend and CookWhat API/vision service on a Raspberry Pi 5. The public route is [hyatin.com/cook/](https://hyatin.com/cook/). Releases use versioned bundles, checksum verification, isolated startup checks, privacy restrictions, browser acceptance and automatic rollback on failure.

The 1.3.9 package preserved the previous stable 1.3.7 rollback configuration. After release, research schedulers on Windows and Pi were disabled and the training workstation was no longer required for serving.

## Restore / reproduce later

The maintainer's private archive retains the exact production code, model weights, feature cache, training evidence, environment descriptions, task definitions, manifests and checksums. Archive packages passed SHA-256 readback and restoration sampling per the final storage report. Production backup restoration was tested on a separate temporary database.

To reproduce the full model:
1. Obtain authorized archive access; verify the manifest hashes and restore to a non-production directory.
2. Use the archived environment and data manifests, not the M1 source tree.
3. Restore matching classifier heads, encoder, ontology and calibration configuration.
4. Validate in isolation, including input and output contracts, privacy limits, sample regressions and latency.
5. Only then follow the archived version-specific deployment and rollback runbook.

No production secrets, host-specific commands, private archive paths or user databases are included in these portfolio docs. The current repository does not ship a one-command 1.3.9 installation or complete reproducible training package. This is an explicit availability limitation, not a claim that the latest code is included.
