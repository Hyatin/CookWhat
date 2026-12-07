"""Whole-catalog reverse recall checks against the stored role and ingredient data."""
import argparse
from collections import Counter
import json
from pathlib import Path
import random

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from backend.app.domain.schemas import RecommendationRequest
from backend.app.recommendation.engine import RecommendationEngine
from backend.app.recommendation.relevance import PANTRY, SEASONING_IDS

GROUPS = ("can_cook_now", "add_few_ingredients", "related")


def audit(engine, ingredients, variants, output):
    totals = Counter()
    failures = []
    rng = random.Random(121)
    saved = output.with_suffix(".progress.json")

    def check(foods, section, target=None):
        trace = {target: {}} if target is not None else None
        result = engine.recommend(RecommendationRequest(foods), include_unavailable=False,
                                  include_related=True, explain=trace)
        totals[section] += 1
        cards = [d for group in GROUPS for d in getattr(result, group)]
        if not cards:
            totals[section + "_empty"] += 1
        for card in cards:
            variant = card.selected_variant
            if not set(variant.used_selected_ids) & set(foods):
                totals["zero_relevance"] += 1
            if any(m.ingredient_id in foods for m in variant.missing_ingredients):
                totals["exact_reported_missing"] += 1
            if variant.availability.value == "CAN_COOK_NOW":
                if variant.missing_ingredients or variant.missing_seasonings or variant.missing_equipment:
                    totals["false_availability"] += 1
        if target is not None:
            decision = trace[target]
            totals[section + "_reason_" + decision.get("reason", "missing_trace")] += 1
            if decision.get("reason") in {"no_index_match", "no_relevant_food"}:
                failures.append({"variant": target, "inputs": foods, "section": section, "trace": decision})

    for index, key in enumerate(sorted(ingredients)):
        check([key], "single")
        if index % 250 == 0:
            saved.write_text(json.dumps(totals, indent=2) + "\n")

    for index, variant in enumerate(variants):
        rows = variant["ingredients"]
        core = {r["ingredient_id"] for r in rows if r["role"] == "CORE"}
        required = {r["ingredient_id"] for r in rows if r["role"] == "REQUIRED"}
        selected = sorted((core or required) - PANTRY - SEASONING_IDS)
        if selected:
            check(selected, "reverse", variant["id"])
            if len(selected) > 1:
                drop = rng.randrange(len(selected))
                check(selected[:drop] + selected[drop + 1:], "subset", variant["id"])
            else:
                totals["single_anchor_subset_empty"] += 1
        else:
            totals["no_stored_food_anchor"] += 1
        if index % 200 == 0:
            saved.write_text(json.dumps(totals, indent=2) + "\n")
    for size in (2, 3, 10, 40, 100):
        for _ in range(12):
            foods = rng.sample(sorted(ingredients), size)
            check(foods, "random")
            check(foods[:1] + foods, "redundant")
    report = {"seed": 121, "totals": totals, "recall_misses": failures}
    output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
    print(dict(totals))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("database", type=Path)
    parser.add_argument("inventory", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    foods = {r["id"] for r in map(json.loads, (args.inventory / "ingredients.jsonl").open())}
    variants = list(map(json.loads, (args.inventory / "recipes.jsonl").open()))
    database = create_engine("sqlite:///" + args.database.resolve().as_uri() + "?mode=ro&uri=true")
    with Session(database) as session:
        engine = RecommendationEngine.from_readonly_catalog(session)
    audit(engine, foods, variants, args.output)
