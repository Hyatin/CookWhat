"""Run locked Beta inference on historical real kitchen scenes on the Pi."""
import argparse
import json
import os
from pathlib import Path
from statistics import median

from PIL import Image, ImageOps

from backend.app.vision.providers.hybrid_candidate import HybridCandidate
from backend.app.vision.runtime import load_provider


def run(manifest, taxonomy, image_root):
    os.environ["COOKWHAT_VISION_MANIFEST"] = str(manifest.resolve())
    os.environ["COOKWHAT_VISION_THREADS"] = "2"
    beta = load_provider()
    modes = {v["ingredient_id"]: v["evidence_mode"] for v in json.loads(taxonomy.read_text())["classes"]}

    def classify(crop):
        # The existing Beta regional strategy is reused only while localization is absent.
        return beta.recognize_with_progress(crop, lambda _phase: None, lambda: False)

    candidate = HybridCandidate(modes, crop_classifier=classify)
    samples = []
    for asset in json.loads((image_root / "source.json").read_text()):
        with Image.open(image_root / asset["path"]) as raw:
            image = ImageOps.exif_transpose(raw).convert("RGB")
            image.thumbnail((1024, 1024))
            with image:
                result = candidate.recognize_image(image)
        samples.append({"file": asset["path"], "latency_ms": result.inference_ms,
                        "ids": [d.top_candidate.ingredient_id for d in result.detections if d.top_candidate],
                        "warnings": result.warnings})
    return {"scene_count": len(samples), "median_ms": median(r["latency_ms"] for r in samples),
            "max_ms": max(r["latency_ms"] for r in samples), "samples": samples,
            "quality_gate": "not_measured_historical_diagnostic_only"}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("beta_manifest", type=Path)
    parser.add_argument("taxonomy", type=Path)
    parser.add_argument("images", type=Path)
    parser.add_argument("report", type=Path)
    args = parser.parse_args()
    args.report.write_text(json.dumps(run(args.beta_manifest, args.taxonomy, args.images), indent=2) + "\n")
