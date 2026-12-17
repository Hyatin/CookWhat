"""Check the private fixed fridge regression with a candidate worker on the Pi."""

import argparse
import hashlib
import json
from pathlib import Path
from time import monotonic

from backend.app.vision.jobs import infer
from backend.app.vision.runtime import load_provider


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("fixture", type=Path)
    parser.add_argument("--preserve-baseline", type=Path)
    args = parser.parse_args()
    fixture = json.loads(args.fixture.read_text())
    photo = args.fixture.with_name(fixture["path"]).read_bytes()
    if hashlib.sha256(photo).hexdigest() != fixture["sha256"]:
        raise ValueError("Private complex regression image digest mismatch")

    provider = load_provider()
    frames = []
    encode = provider.encoder.embedding

    def counted_encode(image):
        frames.append(image.size)
        return encode(image)

    provider.encoder.embedding = counted_encode
    start = monotonic()
    result = infer(provider, photo, lambda _: None, lambda: False, experimental=True)
    candidates = result.get("candidates", [])
    standard = {item["id"] for item in candidates if item["tier"] != "experimental"}
    experimental = {item["id"] for item in candidates if item["tier"] == "experimental"}
    missing = (set(fixture["expectedStandard"]) - standard
               | set(fixture["expectedExperimental"]) - (standard | experimental))
    print(json.dumps(dict(result, strategy=provider.strategy, views=len(frames),
                          elapsed_seconds=round(monotonic() - start, 3), missing=sorted(missing))),
          flush=True)
    required_standard = set(fixture["requiredStandard"])
    required_experimental = set(fixture["requiredExperimental"])
    if args.preserve_baseline:
        baseline = json.loads(args.preserve_baseline.read_text())
        if provider.strategy != baseline["strategy"]:
            raise ValueError("Measured complexity baseline used a different crop strategy")
        required_standard = {row["id"] for row in baseline["candidates"] if row["tier"] != "experimental"}
        required_experimental = {row["id"] for row in baseline["candidates"] if row["tier"] == "experimental"}
    if (result.get("error") or not required_standard <= standard
            or not required_experimental <= (standard | experimental)):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
