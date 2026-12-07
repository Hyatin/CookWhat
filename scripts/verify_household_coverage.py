"""Generate a reproducible household coverage matrix independent of engine ranking."""
import argparse
from collections import Counter
from itertools import combinations
import json
from pathlib import Path
import random

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from backend.app.domain.schemas import RecommendationRequest
from backend.app.recommendation.engine import RecommendationEngine

HOUSEHOLD = ("potato", "tomato", "egg", "beef", "pork", "chicken", "onion",
             "carrot", "cabbage", "tofu", "rice", "noodles")


def examine(database, recipe_inventory):
    rows = list(map(json.loads, recipe_inventory.open()))
    explicit_uses = {
        row["id"]: {r["ingredient_id"] for r in row["ingredients"] if r["role"] in ("CORE", "REQUIRED")}
        for row in rows
    }
    source = create_engine("sqlite:///" + database.resolve().as_uri() + "?mode=ro&uri=true")
    with Session(source) as session:
        engine = RecommendationEngine.from_readonly_catalog(session)
    pairs = list(combinations(HOUSEHOLD, 2))
    triples = random.Random(121).sample(list(combinations(HOUSEHOLD, 3)), 100)
    output = {"cases": [], "counts": Counter()}
    for foods in pairs + triples:
        direct = {rid for rid, ingredients in explicit_uses.items() if set(foods) <= ingredients}
        traces = {rid: {} for rid in direct}
        result = engine.recommend(RecommendationRequest(list(foods)), include_related=True,
                                  include_unavailable=False, explain=traces)
        cards = [*result.can_cook_now[:10], *result.add_few_ingredients[:10], *result.related[:10]]
        names = {card.selected_variant.recipe_id: card.dish_name for card in cards}
        uses_all = [card.selected_variant.recipe_id for card in cards
                    if set(foods) <= set(card.selected_variant.used_selected_ids)]
        if direct:
            outcome = "direct_candidate_recalled" if any(reason.get("reason") != "no_index_match"
                                                          for reason in traces.values()) else "direct_recall_failed"
        else:
            outcome = "covered_via_recipe_relationship" if uses_all else "no_direct_top_10_full_match"
        output["cases"].append({"ingredients": foods, "outcome": outcome, "direct_recipe_count": len(direct),
                                "full_use_top_10_ids": uses_all, "similar_recipes": names,
                                "direct_recall_reasons": dict(Counter(r.get("reason") for r in traces.values()))})
        output["counts"][outcome] += 1
    return output


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("database", type=Path)
    parser.add_argument("recipe_inventory", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    report = examine(args.database, args.recipe_inventory)
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
    print(dict(report["counts"]))
