"""Build development isolation groups without granting training eligibility."""
import argparse
from collections import Counter
import hashlib
from io import BytesIO
import json
from pathlib import Path

import numpy as np
from PIL import Image, ImageOps


def fingerprint(data, transform):
    with Image.open(BytesIO(data)) as original:
        pixels = np.asarray(ImageOps.exif_transpose(original).convert("L").resize((32, 32), Image.Resampling.LANCZOS))
    coefficients = (transform @ pixels @ transform.T).ravel()
    return int.from_bytes(np.packbits(coefficients >= np.median(coefficients[1:])).tobytes())


def group(coco, sources, directory, output):
    images = sorted(coco["images"], key=lambda row: row["sha256"])
    names = {row["id"]: row["name"] for row in coco["categories"]}
    labels = {}
    for box in coco["annotations"]:
        labels.setdefault(box["image_id"], set()).add(names[box["category_id"]])
    parents = list(range(len(images)))
    proxies = {}
    hashes = []
    similarities = 0

    def root(index):
        while parents[index] != index:
            parents[index] = parents[parents[index]]
            index = parents[index]
        return index

    def merge(a, b):
        a, b = sorted((root(a), root(b)))
        parents[b] = a

    transform = np.cos(np.pi / 32 * np.arange(8)[:, None] * (np.arange(32)[None, :] + .5))
    for index, image in enumerate(images):
        source = sources[image["source_id"]]
        data = (directory / image["file_name"]).read_bytes()
        digest = hashlib.sha256(data).hexdigest()
        if digest != image["sha256"] or digest != source["sha256"]:
            raise ValueError(f'SHA256 changed: {image["source_id"]}')
        keys = {"sha256": digest, "scene": source["scene_group"], "original_url": source["original_url"],
                "creator": source.get("author_profile") or source["author"]}
        for kind, value in keys.items():
            merge(index, proxies.setdefault((kind, value), index))
        perceptual = fingerprint(data, transform)
        for previous, other in enumerate(hashes):
            if (perceptual ^ other).bit_count() <= 6:
                merge(index, previous)
                similarities += 1
        hashes.append(perceptual)
    counts, classes = Counter(), {"train": Counter(), "dev": Counter()}
    groups = Counter(root(i) for i in range(len(images)))
    with output.open("w") as stream:
        for index, image in enumerate(images):
            anchor = images[root(index)]["sha256"]
            bucket = int(hashlib.sha256(("cookwhat-hybrid-v1:" + anchor).encode()).hexdigest()[:8], 16)
            split = "dev" if bucket % 5 == 0 else "train"
            counts[split] += 1
            classes[split].update(labels[image["id"]])
            stream.write(json.dumps({"image_id": image["source_id"], "sha256": image["sha256"],
                                     "phash": f"{hashes[index]:016x}", "group": anchor,
                                     "provisional_split": split, "eligible_for_train": False},
                                    ensure_ascii=False) + "\n")
    return {"counts": counts, "class_images": classes, "groups": len(groups),
            "largest_group": max(groups.values()), "near_duplicate_pairs": similarities,
            "official_training_split": False}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("images", "sources", "output"):
        parser.add_argument(name, type=Path)
    args = parser.parse_args()
    with args.sources.open() as stream:
        sources = {row["image_id"]: row for row in map(json.loads, stream)}
    coco = json.loads((args.images / "_annotations.coco.json").read_text())
    print(json.dumps(group(coco, sources, args.images, args.output), ensure_ascii=False, indent=2))
