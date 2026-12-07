"""Summarize paired Windows review timings and compare retained evidence."""
import argparse
from collections import Counter
import json
from pathlib import Path
from statistics import mean

from scripts.tier_hybrid_review import records


def keyed(path):
    return {row["image_id"]: row for row in records(path)}


def summarize(folder, prior, visual):
    out = folder / "results"
    legacy = keyed(out / "paired-legacy.jsonl")
    tier = keyed(out / "paired-tier.jsonl")
    wide = keyed(out / "wide-tier.jsonl")
    fp32 = keyed(out / "paired-escalated-fp32.jsonl")
    fp16 = keyed(out / "paired-escalated-fp16.jsonl")
    prior = keyed(prior)
    visual = {row["image_id"]: row for row in map(json.loads, visual.open())}
    assert legacy.keys() == tier.keys() and fp32.keys() == fp16.keys()
    assert wide.keys() == prior.keys() and visual.keys() <= wide.keys()

    sample = Counter()
    crop_comparison = Counter()
    route_counts = Counter()
    for key, row in wide.items():
        route_counts.update(row["escalations"])
        if key in visual:
            sample[(visual[key]["status"], row["tier"])] += 1
        old = {box["upstream_box_id"]: box for box in prior[key]["upstream_box_evidence"]}
        for box in row["upstream_box_evidence"]:
            expected = box["canonical_id"]
            old_signal = expected in {item["id"] for item in old[box["upstream_box_id"]]["siglip_candidates"]}
            new_signal = expected in {item["id"] for item in box["candidates"]}
            crop_comparison[(old_signal, new_signal)] += 1

    precision = Counter()
    for key, row in fp32.items():
        other = fp16[key]
        a = Counter(candidate["phrase"] for candidate in row["dino_candidates"])
        b = Counter(candidate["phrase"] for candidate in other["dino_candidates"])
        precision["dino_phrase_count_difference"] += sum((a - b).values()) + sum((b - a).values())
        masks = {item["upstream_box_id"]: item["mask_rle"] for item in other["upstream_box_evidence"]}
        for box in row["upstream_box_evidence"]:
            precision["sam_masks_compared"] += 1
            precision["sam_masks_identical"] += masks[box["upstream_box_id"]] == box["mask_rle"]

    def stage(rows):
        return {"images": len(rows),
                "mean_seconds": {key: round(mean(row["timing"][key] for row in rows.values()), 4)
                                 for key in ("total", "dino", "sam", "crop")},
                "peak_torch_allocated_mib": max(row["cuda_peak_allocated_mib"] for row in rows.values())}

    def quick(log):
        result = json.loads((folder / "logs" / log).read_text())
        result["steady_seconds_per_image"] = round(
            (result["read_preprocess_seconds"] + result["crop_inference_seconds"]) / result["images"], 4)
        return result

    telemetry = (folder / "logs" / "paired-gpu.csv").read_text().splitlines()[1:]
    return {"legacy": stage(legacy), "tier_paired": quick("paired-tier.log"),
            "tier_wide": quick("wide-tier.log"), "device_peak_mib": max(int(line.split()[0]) for line in telemetry),
            "escalated_fp32": stage(fp32), "experimental_fp16": stage(fp16), "fp16_agreement": precision,
            "wide_escalations": route_counts,
            "visual_sample_triage": {f"{a}/{b}": n for (a, b), n in sample.items()},
            "canonical_crop_signal_retention": {f"old={a}/new={b}": n for (a, b), n in crop_comparison.items()}}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("folder", "prior", "visual"):
        parser.add_argument(name, type=Path)
    args = parser.parse_args()
    print(json.dumps(summarize(args.folder, args.prior, args.visual), indent=2))
