"""Editorial benchmark spanning cuisines and cooking methods from the real catalog."""
import argparse
import json
from pathlib import Path

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from backend.app.domain.schemas import RecommendationRequest
from backend.app.recommendation.engine import RecommendationEngine

# Positive judgments selected from recipe names and actual use, before running ranking.
CASES = (
    ("american", "Broccoli cheddar soup", 914, ("broccoli", "cheddar")),
    ("british", "Leek and potato soup", 911, ("culinary_leek", "potato")),
    ("bulgarian", "Tomato cucumber and cheese salad", 868, ("tomato", "黄瓜")),
    ("chinese_cantonese", "Steamed scallops with garlic glass noodles", 1195, ("scallop", "vermicelli")),
    ("dutch", "Sauerkraut and potato mash", 997, ("potato", "sauerkraut")),
    ("french", "Creamy carrot soup", 640, ("carrot", "cream")),
    ("german", "Roast goose with apples", 2020, ("apple", "goose")),
    ("indian", "Spinach and paneer", 1662, ("paneer", "spinach")),
    ("italian", "Pasta with tomato and fresh shiitake", 571, ("shiitake", "tomato")),
    ("japanese", "Vinegared wakame and cucumber", 886, ("wakame", "黄瓜")),
    ("korean", "Rolled omelette with carrots", 1803, ("egg", "carrot")),
    ("middle_eastern", "Parsley and bulgur salad", 1045, ("bulgur", "parsley")),
    ("portuguese", "Clams with cilantro and garlic", 1926, ("clam", "cilantro")),
    ("spanish", "Tuna and potato stew", 1917, ("tuna", "potato")),
    ("thai", "Bananas in coconut milk", 1052, ("banana", "coconut_milk")),
)


def run(database):
    db = create_engine("sqlite:///" + database.resolve().as_uri() + "?mode=ro&uri=true")
    with Session(db) as session:
        engine = RecommendationEngine.from_readonly_catalog(session)
    outcomes = []
    for cuisine, title, recipe_id, foods in CASES:
        trace = {recipe_id: {}}
        result = engine.recommend(RecommendationRequest(list(foods), locale="en",
                                  user_equipment=["wok", "pot", "oven", "frying_pan", "saucepan", "steamer"]),
                                  include_unavailable=False, include_related=True, explain=trace)
        lists = {group: [d.selected_variant.recipe_id for d in getattr(result, group)[:10]]
                 for group in ("can_cook_now", "add_few_ingredients", "related")}
        outcomes.append({"cuisine": cuisine, "title": title, "recipe_id": recipe_id, "ingredients": foods,
                         "top_10": lists, "hit": any(recipe_id in ids for ids in lists.values()),
                         "trace": trace[recipe_id]})
    return outcomes


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("database", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    outcomes = run(args.database)
    args.output.write_text(json.dumps(outcomes, indent=2, ensure_ascii=False) + "\n")
    print(sum(r["hit"] for r in outcomes), "/", len(outcomes))
