# Evaluation and performance

[Back to overview](../README.md)

The values below are taken from project release and diagnostic reports provided by the maintainer. The full raw logs are privately archived and are not available in this repository. These are historical measured snapshots, not fresh benchmarks.

## Production vision

| Snapshot | Vocabulary | Measurement |
| --- | ---: | --- |
| 1.3.2 | 12 | Two original refrigerator photos took roughly 15–16 s |
| 1.3.7 | 59 | One difficult drawer scene took 14.8 s; 2/6 user-confirmed ingredients returned |
| 1.3.9 isolated Pi acceptance | 237 | 17 photos; P95 16.21 s; peak recognition-process memory ~1.07 GiB |
| 1.3.9 public acceptance | 237 | 17 photos; P95 15.86 s |

The 1.3.7 candidate crop experiment improved that one drawer scene from 2/6 to 4/6 with experimental recognition enabled, taking 17.5 s. This illustrates the recall/latency trade-off; it is not an all-class accuracy measurement.

The 1.3.9 measurements characterize an interactive still-photo workflow on a resource-constrained, self-hosted Raspberry Pi 5 CPU, not real-time video detection. The GPU workstation is not used for production inference. The two P95 measurements refer to different acceptance environments and must not be interpreted as a server hardware comparison.

Public 1.3.9 acceptance included the original refrigerator photos, multi-ingredient scenes, negative examples, candidate modification, user confirmation, manual additions, recipe recommendation and consent controls. It did not establish reliable per-class accuracy across all 237 supported classes.

## Recipe recommendation (historical 1.2.1 release)

| Metric | Reported result |
| --- | --- |
| Household ingredient combination regressions | 11,851 |
| Human-labeled benchmark cases | 39/39 hit |
| Pi 5 request latency P95, serial | 91 ms |
| Pi 5 request latency P95, four concurrent requests | 470 ms |

These are recommendation measurements, not image processing latency. The benchmark cases are limited and do not imply universal recommendation correctness.

## 1.4.3 · Vision runtime compatibility

The [RC3 paired test](vision/RC3.md) ran the same model on the Pi before and after the Pillow upgrade. These are inference times, excluding public network latency.

| Metric | Previous runtime | RC3 |
| --- | ---: | ---: |
| P50 | 15.699 s | 15.525 s |
| P95 | 17.459 s | 16.030 s |
| Peak process RSS | 907.7 MiB | 925.7 MiB |

Candidate outputs matched on all 63 frozen photos. The labels covered 10 classes, 9 of which were among the 237 enabled classes. This comparison checks compatibility, not overall recognition accuracy. The separate pixel check included two additional fridge photos and matched all 1,495 encoded views byte for byte.

## Interpreting results

The final recognizer expands the number of supported classes by sharing the encoder and fitting lightweight incremental prototype rows. It does not claim an equivalent increase in precision or recall. The available 17-photo acceptance is primarily functional and latency validation, not a statistically representative accuracy study. Detailed class-level positive and negative group counts, hardware configuration and timing traces belong to the separate archive. A future reproducible benchmark should freeze image hashes, versioned weights, source-isolated truth labels and end-to-end timing definitions.
