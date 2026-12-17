"""Replay frozen 12-class decisions against cached complete-photo embeddings."""
import argparse
import hashlib
import json
from pathlib import Path
import sqlite3

import numpy as np

from backend.app.vision.providers.presence_head import PresenceHead
from backend.app.vision.providers.presence_policy import normalized_scorer, recommendations, regional_boxes
from scripts.vision_siglip_expansion import write


def audit(args):
    config = json.loads((args.baseline / "beta-review-policy.json").read_text())
    labels = config["classes"]
    linear = PresenceHead(args.baseline / config["linear"], len(labels))
    mlp = PresenceHead(args.baseline / config["mlp"], len(labels))
    text = np.load(args.baseline / config["vectors"], allow_pickle=False)
    rejects = np.load(args.baseline / config["rejection_vectors"], allow_pickle=False)
    heads = (lambda feature: feature @ text.T, linear.scores, mlp.scores)
    scales = (np.array(config["offsets"]), np.array(config["spreads"]))
    whole = normalized_scorer(heads, config["mode"], scales, rejects, config["rejection_margin"])
    regional = normalized_scorer(heads, config["mode"], scales, rejects, config["regional_rejection_margin"])
    all_scenes = [r for r in json.loads(args.manifest.read_text()) if r["complete"]]
    modes = {"old_full": ("detail_grid", 22), "new_full": ("detail_grid_interleaved", 22),
             "old_limited": ("detail_grid", 17), "new_limited": ("detail_grid_interleaved", 17)}
    outcomes = {}
    with sqlite3.connect(f"{args.cache.resolve().as_uri()}?mode=ro", uri=True) as db:
        for record in all_scenes:
            def vector(box):
                key = hashlib.sha256(json.dumps([record["sha256"], box]).encode()).hexdigest()
                row = db.execute("SELECT vector FROM features WHERE key=?", (key,)).fetchone()
                if row is None:
                    raise ValueError(f"Missing cached view: {record['id']} {box}")
                return np.frombuffer(row[0], dtype="<f4")

            initial = {r["id"] for r in recommendations(whole(vector((0, 0, 1, 1, 1))),
                                                         config["high"], config["review"], labels)}
            cache = {box: regional(vector(box)) for box in regional_boxes("detail_grid")}
            truth = set(record["positive"]) & set(labels)
            measures = {}
            for mode, (strategy, count) in modes.items():
                scores = np.maximum.reduce([cache[box] for box in list(regional_boxes(strategy))[:count]])
                candidates = initial | {r["id"] for r in recommendations(
                    scores, np.full(len(labels), np.inf), config["regional_review"], labels)}
                measures[mode] = dict(candidates=sorted(candidates), hits=sorted(candidates & truth),
                                      extra=sorted(candidates - truth))
            if measures["old_full"] != measures["new_full"]:
                raise RuntimeError("Reordering identical views changed the uncapped result")
            outcomes[record["id"]] = dict(truth=sorted(truth), **measures)
    totals = {mode: {k: sum(len(v[mode][k]) for v in outcomes.values()) for k in ("hits", "extra")} for mode in modes}
    write(args.output, dict(scenes=len(outcomes), totals=totals, outcomes=outcomes))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("manifest", "baseline", "cache", "output"):
        parser.add_argument(f"--{name}", type=Path, required=True)
    audit(parser.parse_args())
