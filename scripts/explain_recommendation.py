"""Explain one catalog variant for a list of canonical food IDs."""
import argparse
import json
from pathlib import Path

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from backend.app.domain.schemas import RecommendationRequest
from backend.app.recommendation.engine import RecommendationEngine


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("database", type=Path)
    parser.add_argument("recipe_id", type=int)
    parser.add_argument("ingredients", nargs="*")
    parser.add_argument("--equipment", nargs="*", default=[])
    parser.add_argument("--staples", nargs="*", default=[])
    parser.add_argument("--exclude", nargs="*", default=[])
    parser.add_argument("--max-minutes", type=int)
    args = parser.parse_args()
    trace = {args.recipe_id: {"stage": "catalog", "reason": "recipe_not_active_or_absent"}}
    db = create_engine("sqlite:///" + args.database.resolve().as_uri() + "?mode=ro&uri=true")
    with Session(db) as session:
        engine = RecommendationEngine.from_readonly_catalog(session)
    request = RecommendationRequest(args.ingredients, staple_ingredients=args.staples,
                                    dietary_exclusions=args.exclude, max_minutes=args.max_minutes,
                                    user_equipment=args.equipment)
    engine.recommend(request, include_unavailable=False, include_related=True, explain=trace)
    print(json.dumps(trace[args.recipe_id], ensure_ascii=False, indent=2))
