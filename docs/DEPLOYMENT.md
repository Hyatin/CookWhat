# Deployment and reproducibility

[Back to overview](../README.md)

## Local source inspection and core setup

The selected 1.3.9-era snapshot contains the application, recommendation, vision and research code. The pyproject requires Python 3.11+ and defines core dependencies plus web, vision-gateway, vision-worker, vision research and dev extras. For the model-independent core source on a POSIX shell:

```bash
python3 -m venv .venv
.venv/bin/pip install "sqlalchemy>=2,<3" "pydantic>=2,<3" "pytest>=8"
.venv/bin/python -m pytest -v
.venv/bin/python scripts/demo_recommend.py --locale en tomato egg
```

The historical M1 report recorded 113 passing tests. The full current pytest suite requires additional dependencies, fixture manifests, and in some cases archived assets. These setup commands and the complete suite were not rerun here. The repository integration directly executed 18 existing synthetic candidate-policy test functions with temporary fixtures; see [source verification](SOURCE_SNAPSHOT.md). To run those tests normally with the dependencies installed, use `python -m pytest tests/vision/test_presence_policy.py -v`. The web/vision-worker dependency groups are listed in [pyproject.toml](../pyproject.toml); check the archived lock/environment for the production versions.

For the original ingestion commands and structure, see [M1 README](M1-README.md). The source synchronization command may download external data; review the source manifest and license before using it.

## Production 1.3.9

The production stack is a separately maintained Mainweb frontend and CookWhat API/vision service on a Raspberry Pi 5. The public route is [hyatin.com/cook/](https://hyatin.com/cook/). Releases use versioned bundles, checksum verification, isolated startup checks, privacy restrictions, browser acceptance and automatic rollback on failure.

The 1.3.9 package preserved the previous stable 1.3.7 rollback configuration. After release, research schedulers on Windows and Pi were disabled and the training workstation was no longer required for serving.

## Restore / reproduce later

The maintainer's private archive retains the exact production code, model weights, feature cache, training evidence, environment descriptions, task definitions, manifests and checksums. Archive packages passed SHA-256 readback and restoration sampling per the final storage report. Production backup restoration was tested on a separate temporary database.

To reproduce the full model:
1. Obtain authorized archive access; verify the manifest hashes and restore to a non-production directory.
2. Use the archived environment, data manifests and exact versioned source inputs; this selected GitHub snapshot is not the complete release bundle.
3. Restore matching classifier heads, encoder, ontology and calibration configuration.
4. Validate in isolation, including input and output contracts, privacy limits, sample regressions and latency.
5. Only then follow the archived version-specific deployment and rollback runbook.

The current repository does not ship the exact frozen release package, model weights, production databases, full fixtures or every ingress configuration file. The source UI contains a 1.3.5 version string which the [release assembler](../scripts/build_vision237_release.py) replaces with 1.3.9 in the generated bundle; this is intentional build-time substitution, not evidence that the production release is 1.3.5. Deployment scripts reference host-specific resources and must not be blindly executed on a fresh machine. No production service was changed by the GitHub merge.
