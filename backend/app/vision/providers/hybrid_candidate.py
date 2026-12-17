"""Private hybrid candidate. A missing component leaves the corresponding evidence absent."""
from dataclasses import asdict
from subprocess import SubprocessError
from time import monotonic

from ..hybrid import Evidence, fuse, packaging_candidates
from ..schemas import BBox, RecognitionResult


class HybridCandidate:
    model_id = "cookwhat-hybrid-experimental"

    def __init__(self, modes, *, detector=None, crop_classifier=None, barcode_reader=None,
                 product_index=None, ocr_reader=None, packaging_aliases=None, max_regions=6, student=None,
                 corroboration_routes=None):
        self.routes = corroboration_routes or {}
        self.modes = {**modes, **{key: "text" for key, route in self.routes.items()
                                 if not route["visual_exact_allowed"]}}
        self.detector = detector
        self.crop_classifier = crop_classifier
        self.barcode_reader = barcode_reader
        self.product_index = product_index
        self.ocr_reader = ocr_reader
        self.packaging_aliases = packaging_aliases or {}
        self.max_regions = max_regions
        self.student = student

    def recognize_image(self, image, cancelled=lambda: False):
        start = monotonic()
        full = BBox(0, 0, 1, 1)
        evidence, warnings = [], []
        if self.student:
            evidence.extend(self.student(image))
        if self.detector:
            proposals = [box for box in self.detector(image) if box.is_valid()][:self.max_regions]
        else:
            proposals = []
            if not self.student:
                warnings.append("detector_unavailable")
        width, height = image.size
        for box in proposals or [full]:
            if cancelled():
                break
            bounds = (int(box.x1 * width), int(box.y1 * height), int(box.x2 * width), int(box.y2 * height))
            if bounds[2] <= bounds[0] or bounds[3] <= bounds[1]:
                continue
            with image.crop(bounds) as crop:
                if self.crop_classifier:
                    for candidate in self.crop_classifier(crop):
                        # The inherited threshold tier is ordinal evidence, not a probability.
                        evidence.append(Evidence(candidate["id"], "siglip",
                                                 1.0 if candidate["tier"] == "high" else 0.5, box))
                if self.barcode_reader and self.product_index:
                    for barcode in self.barcode_reader(crop):
                        identifier = self.product_index.lookup(barcode)
                        if identifier:
                            evidence.append(Evidence(identifier, "barcode", 1.0, box))
                if self.ocr_reader and self.packaging_aliases:
                    try:
                        text = self.ocr_reader(crop)
                    except (OSError, ValueError, SubprocessError):
                        warnings.append("ocr_unavailable")
                    else:
                        evidence.extend(Evidence(identifier, "ocr", 0.5, box)
                                        for identifier in packaging_candidates(text, self.packaging_aliases))
        routed = []
        for item in evidence:
            route = self.routes.get(item.ingredient_id)
            if (route and not route["visual_exact_allowed"] and item.source not in {"barcode", "ocr"}):
                parent = route.get("visual_ancestor")
                if parent and self.modes.get(parent) not in {None, "text"}:
                    routed.append(Evidence(parent, item.source, item.score, item.bbox))
            else:
                routed.append(item)
        evidence = routed
        if proposals or self.student:
            detections = fuse(evidence, self.modes)
        else:
            # Whole-photo presence scores can refer to several distant objects.
            visual = {item.ingredient_id: item for item in evidence if item.source == "siglip"}
            packaging = [item for item in evidence if item.source != "siglip"]
            detections = [d for item in visual.values() for d in fuse([item], self.modes) if d.candidates]
            detections.extend(fuse(packaging, self.modes))
        return RecognitionResult(detections, (monotonic() - start) * 1000, self.model_id, warnings)

    def recognize_with_progress(self, image, phase, cancelled):
        phase("regional")
        result = self.recognize_image(image, cancelled)
        return [{"id": row.candidates[0].ingredient_id, "tier": "review",
                 "status": row.status.value, "bbox": asdict(row.bbox),
                 "alternatives": [candidate.ingredient_id for candidate in row.candidates[1:]]}
                for row in result.detections if row.candidates]
