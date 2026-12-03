# CookWhat M2 — Vision Model Candidates

## Candidate A: Grounding DINO (Swin-T)

| Field | Value |
|---|---|
| Repository | https://github.com/IDEA-Research/GroundingDINO |
| Revision | v0.1.0-alpha (Swin-T) |
| Code License | Apache-2.0 ✅ |
| Weights License | Apache-2.0 ✅ |
| **Status** | **PERFORMANCE_REJECTED** |
| Runtime | PyTorch (CPU mode, CUDA extensions unavailable) |
| Model Size | 662 MB |
| SHA-256 | `3b3ca2563c77c69f651d7bd133e97139c186df06231157a64c507099c52bc799` |
| Pi 5 Load Time | ~1.9s |
| Pi 5 Cold Inference | ~21,500ms |
| Pi 5 Warm Median | ~20,860ms |
| Pi 5 Memory (RSS) | ~1.5 GB |
| Rejection Reason | ~21s inference on Pi 5 CPU — too slow for production |

## Candidate B: YOLO-World v2.1

| Field | Value |
|---|---|
| Repository | https://github.com/AILab-CVC/YOLO-World |
| Revision | v2.1 |
| Code License | **GPL-3.0** |
| Weights License | **GPL-3.0** |
| **Status** | **LICENSE_REJECTED** |
| Rejection Reason | GPL-3.0 copyleft incompatible with CookWhat's intended licensing |

## Candidate C: OWL-ViT (google/owlvit-base-patch32)

| Field | Value |
|---|---|
| Repository | https://huggingface.co/google/owlvit-base-patch32 |
| HF Revision | `cbc355fb364588351c5d51c7f74465e8e7ec6f72` (pinned) |
| Code License | Apache-2.0 ✅ |
| Weights License | Apache-2.0 ✅ |
| **Status** | **PROVISIONAL_LEADING_CANDIDATE** |
| Runtime | PyTorch / HuggingFace Transformers |
| Model Size | 587 MB |
| Key Artifacts | model.safetensors (613MB), config.json, preprocessor_config.json, tokenizer files |
| Pi 5 Load Time | ~1.2s |
| Pi 5 Cold Inference | ~1,930ms |
| Pi 5 Warm Median | ~1,886ms |
| Pi 5 Memory (RSS) | ~1.5 GB |
| Provisional Reason | License OK, latency OK, accuracy NOT YET VERIFIED |
| **Accuracy Gate** | **BLOCKED_BY_DATA** |

## Status Definitions

| Status | Meaning |
|---|---|
| `LICENSE_REJECTED` | Fails license hard gate — cannot be used |
| `PERFORMANCE_REJECTED` | License OK but too slow on target hardware |
| `PROVISIONAL_LEADING_CANDIDATE` | Passes license + performance, awaiting accuracy benchmark |
| `PRODUCTION_SELECTED` | All gates passed — license, performance, accuracy |

## Benchmark Conditions

- **Device:** Raspberry Pi 5 (8GB RAM, aarch64, Debian trixie)
- **CPU:** Cortex-A76, 4 cores
- **Python:** 3.13.5
- **PyTorch:** 2.13.0+cpu
- **Transformers:** 4.39.3
- **Warmup:** 5 runs after cold start

## Decision

OWL-ViT is the **provisional leading candidate**. It passes license (Apache-2.0) and performance (~1.9s on Pi 5 CPU). Accuracy evaluation requires real benchmark images — see `docs/vision/benchmark_capture_plan.md`.
