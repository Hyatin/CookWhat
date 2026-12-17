"""Export the locked whole-image SigLIP2 pilot configuration for local integration."""
import argparse
import hashlib
import json
from pathlib import Path

import numpy as np

from evaluate_presence_pilot import FOOD, encode_prompts, session


def sha(path):
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("assets", type=Path)
    parser.add_argument("calibration", type=Path)
    args = parser.parse_args()
    lock = json.loads(args.calibration.read_text())
    if lock["model"] != "siglip2" or lock["split"] != "calibration":
        parser.error("Expected a SigLIP2 calibration report")
    for artifact, digest in lock["weights"].items():
        if sha(args.assets / artifact) != digest:
            parser.error(f"Calibration weight mismatch: {artifact}")
    thresholds = {key: value for key, value in lock["thresholds"]["whole"].items() if value is not None}
    if not thresholds:
        parser.error("No calibrated thresholds")
    prompts = [f"a photo of {description}" for key in thresholds for description in FOOD[key]]
    vectors = args.assets / "pilot-vectors.npy"
    np.save(vectors, encode_prompts(session(args.assets / "text.onnx", 2),
                                  args.assets / "tokenizer.json", prompts).reshape(len(thresholds), -1, 768))
    vision, = lock["weights"].keys() - {"text.onnx", "tokenizer.json"}
    (args.assets / "pilot-manifest.json").write_text(json.dumps(dict(
        weights=vision, weights_sha256=lock["weights"][vision], vectors=vectors.name,
        vectors_sha256=sha(vectors), classes=list(thresholds), thresholds=thresholds,
    ), indent=2) + "\n")


if __name__ == "__main__":
    main()
