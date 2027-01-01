# Model card: CookWhat Vision 1.3.9 Beta

[Back to overview](../README.md)

> Production note: the CookWhat 1.4.4 web/content maintenance release keeps this same Vision 1.3.9 Beta worker, model weights, thresholds and 237 classes unchanged. Product copy and localized recipe descriptions were updated; no model retraining or vocabulary expansion was part of 1.4.4.

| Field | Description |
| --- | --- |
| Model design | Frozen pretrained SigLIP 2 encoder; 768-dimensional visual embeddings, baseline scoring and incremental weighted prototype heads |
| Production vocabulary | 237 supported ingredient classes: 52 standard and 185 Beta prototypes |
| Input | User-supplied ingredient photo; bounded multiscale image views |
| Output | Ranked ingredient candidates mapped to canonical IDs, awaiting confirmation |
| Deployment | Self-hosted Raspberry Pi 5 server, ONNX Runtime CPU worker |
| Training environment | Windows / WSL2, RTX 3070 Ti laptop GPU |
| Release date | 17 December 2026 |
| Weights | Private archived release artifacts; not provided in this repository |
| Implementation | [Encoder](../backend/app/vision/providers/siglip2.py), [runtime](../backend/app/vision/runtime.py), [release assembler](../scripts/build_vision237_release.py) |

## Intended use

Assist home cooks in discovering recipes for ingredients they have. It is an interactive suggestion tool, not a definitive object inventory. Beta is enabled by default and can be disabled. Suggestions can be edited, removed or supplemented manually. The system can operate without visual recognition.

## Out-of-scope use

Do not rely on predictions to identify allergens, food spoilage, edibility, safe cooking temperatures, species of hazardous foods, or product composition. Similar-looking ingredients, cuts of meat, powders and processed foods may require packaging evidence or manual verification.

## Evaluation

The final public acceptance reported 17 photos and P95 end-to-end single-photo processing of 15.86 seconds. It included real multi-ingredient scenes, non-food rejection and interaction regressions. A default-mode example produced a correct cabbage candidate alongside false grape and white radish suggestions. The 185 Beta classes do not have a uniform independently established precision or recall level. No aggregated production mAP, macro-F1 or all-237-class recall is reported here.

## Known limitations

- Small and occluded ingredients, cluttered refrigerators and mixed containers.
- Domain shift, lighting and camera conditions.
- Closely related identities and processed / raw ingredient ambiguity.
- False positives among long-tail Beta classes; missing predictions are possible.
- Runtime dominated by multiple image encoding passes on the Pi CPU.
- OCR and barcode assistance remain future integration directions, not guarantees about the current public photo pipeline.

## Human control and privacy

No candidate is silently accepted as a confirmed ingredient. The final architecture processes HTTPS uploads on the maintainer's Raspberry Pi 5 server, not on the visitor's device, without a per-request cloud VLM call. User feedback is opt-in. The final archive reported no file at the configured authorized feedback path, so no accumulated feedback corpus is claimed.

See [benchmarks](BENCHMARKS.md), [training](TRAINING.md) and [privacy/security](../SECURITY.md).
