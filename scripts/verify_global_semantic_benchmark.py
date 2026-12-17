"""Evaluate source-evidence judgments generated without recommendation output."""
import argparse
from collections import Counter, defaultdict
import json
from pathlib import Path
import random

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from backend.app.domain.schemas import RecommendationRequest
from backend.app.recommendation.engine import RecommendationEngine
from scripts.verify_global_household_matrix import GROUPS, TOOLS


def load(path):
    with path.open() as stream:
        return list(map(json.loads, stream))


def build(evidence):
    rng = random.Random(30501)
    rows = {r["id"]: r for r in evidence}
    essential = {rid: {i["id"] for i in r["ingredients"] if i["stored_role"] in {"CORE", "REQUIRED"}}
                 for rid, r in rows.items()}
    explicit = {rid: {i["id"] for i in r["ingredients"]} for rid, r in rows.items()}
    by_cuisine = defaultdict(list)
    for r in rows.values():
        named = sorted({i["id"] for i in r["ingredients"] if i["stored_role"] in {"CORE", "REQUIRED"}
                        and any(i["name_matches"].values()) and all(i["step_numbers"].values())})
        if len(named) < 2:
            continue
        rng.shuffle(named)
        by_cuisine[r["cuisine"]].append((r, list(reversed(named))))
        by_cuisine[r["cuisine"]].append((r, named))
    for pool in by_cuisine.values():
        rng.shuffle(pool)

    seen, judgments = set(), []
    while len(judgments) < 375 and any(by_cuisine.values()):
        for cuisine, pool in sorted(by_cuisine.items(), key=lambda p: str(p[0])):
            if not pool:
                continue
            row, anchors = pool.pop()
            index = len(judgments)
            mode = ["full_named_pair", "missing_named_item", "three_selected", "missing_equipment"][index % 4]
            if mode == "three_selected" and len(anchors) < 3:
                remainder = sorted(essential[row["id"]] - set(anchors))
                if not remainder:
                    continue
                anchors.append(remainder[0])
            size = {"full_named_pair": 2, "three_selected": 3, "missing_named_item": 1, "missing_equipment": 2}[mode]
            foods = tuple(sorted(anchors[:size]))
            signature = (foods, mode)
            if signature in seen:
                continue
            seen.add(signature)
            candidates = [rid for rid, ingredients in explicit.items()
                          if not set(foods) & ingredients and rows[rid]["cuisine"] == cuisine]
            judgments.append({"cuisine": cuisine, "method": row["method"], "kind": mode, "inputs": foods,
                              "equipment": [] if mode == "missing_equipment" else TOOLS,
                              "positive": {"recipe": row["id"], "name": row["names"],
                                           "basis": "title_and_bilingual_step_ingredient_evidence",
                                           "named_anchors": anchors[:2]},
                              "negative": [{"recipe": rid, "name": rows[rid]["names"],
                                            "basis": "same_cuisine_zero_literal_ingredient_overlap"}
                                           for rid in rng.sample(candidates, min(5, len(candidates)))],
                              "semantic_review": "source_evidence_weak_labels"})
            if len(judgments) == 375:
                break
    return judgments


def evaluate(engine, judgments):
    counts = Counter()
    for case in judgments:
        key = case["positive"]["recipe"]
        trace = {key: {}}
        result = engine.recommend(RecommendationRequest(case["inputs"], user_equipment=case["equipment"]),
                                  include_unavailable=False, include_related=True, explain=trace)
        lists = {group: [r.selected_variant.recipe_id for r in getattr(result, group)[:10]] for group in GROUPS}
        top = set().union(*lists.values())
        negatives = {n["recipe"] for n in case["negative"]}
        counts["cases"] += 1
        counts["positive_top10"] += int(key in top)
        counts["negative_labels"] += len(negatives)
        counts["negative_top10_needs_relation_review"] += len(negatives & top)
        counts["cuisine:" + str(case["cuisine"])] += 1
        case.update(groups=lists, trace=trace[key], positive_top10=key in top,
                    flagged_negatives=sorted(negatives & top))
    return counts


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("database", type=Path)
    parser.add_argument("evidence", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    judgments = build(load(args.evidence))
    db = create_engine("sqlite:///" + args.database.resolve().as_uri() + "?mode=ro&uri=true")
    with Session(db) as session:
        engine = RecommendationEngine.from_readonly_catalog(session)
    metrics = evaluate(engine, judgments)
    args.output.write_text(json.dumps({"summary": metrics, "cases": judgments}, ensure_ascii=False, indent=2) + "\n")
    print(metrics)
