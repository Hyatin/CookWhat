# Training and experimental development

[Back to overview](../README.md)

## Research question

Can a practical food-ingredient recognition system run locally on a Raspberry Pi 5 without invoking a large vision-language model for every photo, while increasing coverage incrementally on a modest 8 GB GPU?

## Evolution and decision log

| Approach | Work performed | Outcome |
| --- | --- | --- |
| Whole-image SigLIP 2 | Early private baseline and real kitchen photos | Useful for limited vocabulary; clutter and small targets caused misses |
| Multimodal teachers | Qwen3-VL and InternVL inference/semantic comparisons | Useful auxiliary identity evidence; not reliable enough to serve as independent ground truth |
| Grounding DINO + SAM 2.1 | Localization and mask assistance, FP32 batch review | Region evidence for training curation; not the production recognizer |
| D-FINE Small / RF-DETR Small | Actual specialist full-image training, Gold/Silver and class-balanced experiments | Small diagnostic sets and out-of-vocabulary false positives limited readiness; not the final architecture |
| Frozen SigLIP 2 + specialist heads | Transfer learning using regional embeddings and incremental fitting | Selected for incremental coverage, feature reuse and local deployment |
| Multiscale overlapping crops | Whole photo, coarse and finer shifted views | Better multi-object recall at the cost of more encoding work |

A recorded eight-image teacher comparison reported Qwen3-VL-8B NF4 F1 54.5% and InternVL3.5-2B BF16 F1 57.1%; an intersection of InternVL and Qwen 4B predictions reported F1 62.5%. These tiny diagnostic results are neither generalizable rankings nor production accuracy figures.

A 31-image D-FINE / RF-DETR Pi diagnostic recorded P95 inference times of 1.57 s and 3.06 s respectively, but both hit only 7 of 18 in-vocabulary truth items and produced false positives on all 12 out-of-vocabulary-only images in that diagnostic. The models were investigated rather than promoted to production.

## Final training path

1. Collect and deduplicate licensed source candidates; map target IDs and food states.
2. Associate source boxes with teacher identity and localization evidence; keep ambiguous cases separate.
3. Build source-isolated training / calibration / independent evaluation partitions.
4. Extract regional embeddings using the frozen SigLIP 2 encoder on the RTX 3070 Ti under WSL2.
5. Fit incremental specialist heads using cached embeddings where possible; preserve existing heads and version their artifacts.
6. Replay independent complete photos with per-class positive, negative and uncertain labels; calibrate and inspect confusions.
7. Package a selected head set, run Pi/browser regression and deploy with rollback.

The exact loss functions, feature dimensions, class thresholds and hyperparameters of the final production bundle are not present in the historical GitHub source tree; consult the private training manifests and checkpoints rather than inferring them from this summary.

## Engineering at scale

Long experiments exposed a data/validation bottleneck, not a demonstrated Pi hardware ceiling. In one 12-hour audit the recorded model-stage time was only about 18 minutes; hardware utilization was not separately sampled. Candidate collection, small-batch holding and long-tail evidence were material delays. The pipeline was revised toward asynchronous stages, content-addressed feature/score reuse, resumable tasks and stall recovery. Disk capacity guards and quiet Windows scheduled launches reduced operational risks.

## Release decision

Initial deployment used 12 visual classes. Multiple releases grew coverage to 59. In December 2026, the scope was frozen at 237 already-trained classes rather than waiting indefinitely for all 300 targets to pass strict per-class promotion gates. The 1.3.9 release kept 52 standard classes and exposed 185 additional candidates under a default-on, user-disableable Beta tier. Users confirm candidates before recommendations. It is a product iteration trade-off, not evidence that all heads have equal precision.

Knowledge distillation, further fine-grained detector training and model compression are future avenues unless a specific completed experiment is documented. The deployed approach should not be described as a completed distillation of a large model.

The latest production acceptance and all training artifacts were archived; Windows and Pi research schedulers are paused.
