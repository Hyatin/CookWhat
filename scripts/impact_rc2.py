"""Measure feasibility at the old exact requirements boundary."""

import json
import sys
from collections import Counter
from pathlib import Path

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from backend.app.domain.models import RecipeVariant
from backend.app.recommendation.classifier import classify_variant
from backend.app.recommendation.engine import RecommendationEngine


def impact(path):
    engine = create_engine("sqlite:///" + path.resolve().as_uri() + "?mode=ro&uri=true")
    added = {}
    for rid, key, _ in json.loads(Path("data/maintenance/food-143.json").read_text()):
        added.setdefault(rid, set()).add(key)
    counts = Counter()
    with Session(engine) as session:
        e = RecommendationEngine(session)
        e._ensure_cache()
        for rid, keys in added.items():
            v = session.get(RecipeVariant, rid)
            req = v.recipe_ingredients
            old = [r for r in req if r.ingredient_id not in keys]
            foods = {r.ingredient_id for r in old}
            tools = {r.equipment_id for r in v.recipe_equipment}

            def run(rows, available, v=v, tools=tools):
                return classify_variant(
                    rows,
                    v.recipe_equipment,
                    available,
                    tools,
                    set(),
                    e._ingredient_map,
                    e._ancestor_map,
                    e._substitution_map,
                    frozenset((v.dish_id, v.variant_type, "dish:" + v.dish_id)),
                )[0].value

            counts[run(old, foods), run(req, foods), run(req, foods | keys)] += 1
    engine.dispose()
    print(counts)


if __name__ == "__main__":
    impact(Path(sys.argv[1]))
