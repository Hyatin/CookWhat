"""Preserve verified cohorts while recovering unused licensed historical source boxes."""
from collections import Counter
import json
from pathlib import Path

from scripts.vision_siglip_expansion import digest, write

ROOT = Path("data/staging/vision-300-agile")
LEGACY = Path("data/staging/hybrid-scale")
DEST = ROOT / "delta-source-03"


def run():
    base = ROOT / "refreshed-source"
    baseline = json.loads(Path("/opt/cookwhat/releases/1.3.2-752085c-49e92acb167a/model/beta-review-policy.json").read_text())
    fitted = json.loads((ROOT / "bulk-02/results/fit.json").read_text())
    records = json.loads(Path("data/vision/hybrid/vision300-targets-v1.json").read_text())["targets"]
    allowed = {r["ingredient_id"] for r in records
               if r.get("evidence_requirement") != "ocr_or_gtin_corroboration_required"}
    allowed.difference_update(baseline["classes"])
    allowed.difference_update(fitted["classes"])
    split = {r["image_id"]: r for r in map(json.loads, (LEGACY / "training/provisional-split.jsonl").read_text().splitlines())}
    seen = set()
    rows, counts = [], Counter()
    (DEST / "images").mkdir(parents=True, exist_ok=True)

    def store(row, source):
        if row["sha256"] in seen:
            return
        seen.add(row["sha256"])
        path = f"images/{row['sha256']}{source.suffix.lower()}"
        if not (DEST / path).exists():
            (DEST / path).hardlink_to(source)
        rows.append(dict(row, path=path))

    for row in json.loads((base / "manifest.json").read_text()):
        boxes = [b for b in row["boxes"] if b["ingredient_id"] in allowed]
        if boxes:
            store(dict(row, boxes=boxes), base / row["path"])
    for row in map(json.loads, (LEGACY / "openimages/assets.jsonl").read_text().splitlines()):
        provenance = split.get(row["image_id"])
        if (row.get("status") != "staged_upstream_boxes" or row["sha256"] in seen
                or not provenance or provenance["sha256"] != row["sha256"]
                or provenance["provisional_split"] != "train" or row.get("rotation") not in {"0", "0.0"}
                or not row.get("author") or not row.get("landing_url")
                or not row.get("license", "").replace("http://", "https://", 1).startswith(
                   "https://creativecommons.org/licenses/by/")):
            continue
        width, height = row["width"], row["height"]
        boxes = []
        for i, box in enumerate(row["boxes"]):
            if box.get("mapping") != "direct" or box["ingredient_id"] not in allowed:
                continue
            x, y, right, bottom = box["bbox_xyxy_normalized"]
            if 0 <= x < right <= 1 and 0 <= y < bottom <= 1:
                boxes.append(dict(id=f"{row['image_id']}:{i}", ingredient_id=box["ingredient_id"],
                                  bbox=[x*width, y*height, (right-x)*width, (bottom-y)*height]))
                counts[box["ingredient_id"]] += 1
        if boxes:
            store(dict(id=row["image_id"], sha256=row["sha256"], size=[width,height], split="train",
                       grade="Bronze", weight=.30, group=row.get("author_profile") or row["author"],
                       source_url=row["landing_url"], license=row["license"], boxes=boxes,
                       evidence="legacy-openimages-direct-human-box"), LEGACY / "openimages" / row["path"])
    manifest = DEST / "manifest.json"
    write(manifest, rows)
    summary = dict(images=len(rows), additional_original_boxes=dict(counts), source_sha256=digest(manifest))
    write(DEST / "summary.json", summary)
    return summary


if __name__ == "__main__":
    print(json.dumps(run(), ensure_ascii=False))
