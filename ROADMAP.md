# Future roadmap

## Current status

CookWhat 1.3.10 is deployed, retaining the 1.3.9 Beta vision worker unchanged. Concentrated research is paused and compute is not continuously running. Improvements should be driven by actual use, maintenance needs and evidence.

## Potential next phases (not committed release dates)

| Direction | Intended outcome |
| --- | --- |
| User-driven maintenance | Diagnose high-impact false positives, missed ingredients and ranking errors using consented feedback |
| Broader vocabulary | Explore 300 and 600+ classes, with the longer-term aim of covering the complete 1,181-entity ingredient ontology through visual recognition, OCR, barcode evidence and user confirmation. Not all entities can be distinguished from images alone. |
| Fine-grained recognition | Improve small, occluded and visually similar ingredients; evaluate detection or localized classification |
| Multimodal identity | Integrate OCR, barcode/product evidence and ontology hierarchy; explicitly request confirmation for ambiguous identities |
| Active learning | Prioritize real-world errors and diverse source groups; version ground truth and hold out test sets |
| Compression and distillation | Investigate teacher–student training, quantization and edge execution optimization, subject to measured trade-offs |
| Recommendation | Expand useful recipe coverage and personalize kitchen preferences without bypassing exclusions |
| Native experiences | Explore mobile capture and on-device inference, depending on demand and resources |

Future work should preserve the current functioning release, baseline performance and the ability to rollback. Define explicit evaluation criteria, class-level sample sizes and uncertainty; avoid claiming plans as shipped features. Do not automatically restart research tasks.
