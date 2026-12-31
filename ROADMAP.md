# Future roadmap

## Current status

CookWhat Phase II was deployed on 19 December 2026. The 1.4.3 maintenance release (27 December 2026) retains 237 vision classes with upgraded Worker dependencies. The catalogue is frozen at 26,156 active records (26,198 total), 3,631 canonical ingredients. **Project status: Maintenance Mode.** Bilingual coverage (variant-level, remeasured 1 January 2027): 10.9% fully bilingual on 1.4.3; 13.7% in the 1.4.4 content patch (736 accepted translations, 304 held in a review queue). The full translation programme is paused. Concentrated research is paused and compute is not continuously running. Improvements should be driven by actual use, maintenance needs and evidence.

## Potential next phases (not committed release dates)

| Direction | Intended outcome |
| --- | --- |
| Recipe translation (deferred, on demand) | Chinese–English recipe translation is paused after the first 1,000-recipe batch; remaining work (~22k records) proceeds only on demand, without a committed completion date. Resumable state, ranked queue and tooling are archived; preserve source quantities, ingredients and steps and validate quality before publishing. No new recipe expansion is planned. |
| User-driven maintenance | Diagnose high-impact false positives, missed ingredients and ranking errors using consented feedback |
| Broader vocabulary | Explore 300 and 600+ classes, with the longer-term aim of covering the expanded 3,631-entity ingredient ontology through visual recognition, OCR, barcode evidence and user confirmation. Not all entities can be distinguished from images alone. |
| Fine-grained recognition | Improve small, occluded and visually similar ingredients; evaluate detection or localized classification |
| Multimodal identity | Integrate OCR, barcode/product evidence and ontology hierarchy; explicitly request confirmation for ambiguous identities |
| Active learning | Prioritize real-world errors and diverse source groups; version ground truth and hold out test sets |
| Compression and distillation | Investigate teacher–student training, quantization and edge execution optimization, subject to measured trade-offs |
| Recommendation | Improve useful recipe ranking and personalize kitchen preferences without bypassing exclusions |
| Native experiences | Explore mobile capture and on-device inference, depending on demand and resources |

Future work should preserve the current functioning release, baseline performance and the ability to rollback. Define explicit evaluation criteria, class-level sample sizes and uncertainty; avoid claiming plans as shipped features. Do not automatically restart research tasks.
