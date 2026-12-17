"""Measure confirmation and coverage trade-offs using already captured model outputs."""
import argparse
import json
from pathlib import Path

from scripts.score_ingredient_list_benchmark import score


def compare(roster, aliases, beta, vlm, vocabulary):
    beta_rows = {row["id"]: row for row in score(roster, aliases, beta)["per_image"]}
    vlm_rows = {row["id"]: row for row in score(roster, aliases, vlm)["per_image"]}
    common = beta_rows.keys() & vlm_rows.keys()
    variants = {"agreement": [], "union": [], "route_by_beta_vocabulary": []}
    for key in sorted(common):
        light, wide = beta_rows[key], vlm_rows[key]
        a, b = set(light["mapped"]), set(wide["mapped"])
        proposals = {"agreement": a & b, "union": a | b,
                     "route_by_beta_vocabulary": a | (b - vocabulary)}
        for name, ids in proposals.items():
            items = [{"id": ingredient} for ingredient in sorted(ids)]
            if name != "agreement":
                items.extend({"name": item} for item in wide["unresolved"])
            variants[name].append({"id": key, "sha256": roster[key]["sha256"], "raw": None,
                                   "predictions": items, "seconds": light["seconds"] + wide["seconds"],
                                   "peak_rss_mib": 0, "cuda_peak_reserved_mib": None})
    output = {}
    for name, rows in variants.items():
        results = score(roster, aliases, rows)
        for key in ("seconds_p50", "seconds_p95", "max_rss_mib", "max_cuda_reserved_mib"):
            del results[key]
        output[name] = results
    return output


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("roster", "aliases", "beta", "vlm", "beta_policy"):
        parser.add_argument(name, type=Path)
    args = parser.parse_args()
    def read(path):
        with path.open() as stream:
            return list(map(json.loads, stream))
    result = compare({row["id"]: row for row in read(args.roster)}, json.loads(args.aliases.read_text()),
                     read(args.beta), read(args.vlm), set(json.loads(args.beta_policy.read_text())["classes"]))
    print(json.dumps(result, ensure_ascii=False, indent=2))
