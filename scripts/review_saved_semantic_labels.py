"""Review the existing weak labels against ontology evidence without consulting ranks."""
import argparse
from collections import Counter
import json
from pathlib import Path

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from backend.app.domain.models import Ingredient, Substitution
from backend.app.recommendation.classifier import build_ancestor_map
from backend.app.recommendation.engine import RecommendationEngine
from backend.app.recommendation.relevance import PROCESSING_RECALL_EDGES
from scripts.verify_global_semantic_benchmark import evaluate


def review(database, recipes, cases):
    db = create_engine("sqlite:///" + database.resolve().as_uri() + "?mode=ro&uri=true")
    with Session(db) as session:
        ancestors = build_ancestor_map({i.id: i for i in session.query(Ingredient)})
        relations = {(i.from_ingredient_id, i.to_ingredient_id) for i in session.query(Substitution)}
        engine = RecommendationEngine.from_readonly_catalog(session)
    relations.update(PROCESSING_RECALL_EDGES)
    changed = Counter()
    for case in cases:
        candidates = set(case["inputs"])
        retained = []
        discarded = []
        for label in case["negative"]:
            related = []
            for item in recipes[label["recipe"]]["ingredients"]:
                ingredient = item["ingredient_id"]
                for food in candidates:
                    if (ingredient == food or ingredient in ancestors.get(food, ())
                        or food in ancestors.get(ingredient, ()) or (ingredient, food) in relations
                        or (food, ingredient) in relations):
                        related.append([food, ingredient])
            if related:
                discarded.append({**label, "basis": "catalog_relation_for_review", "related": sorted(related)})
                changed["negative_label_withdrawn"] += 1
            else:
                retained.append(label)
        case["negative"] = retained
        case["withdrawn_negatives"] = discarded
        case["semantic_review"] = "weak_labels_checked_against_catalog_relations"
    return {"label_review": changed, "summary": evaluate(engine, cases), "cases": cases}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("database", type=Path)
    parser.add_argument("recipe_inventory", type=Path)
    parser.add_argument("saved_benchmark", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    with args.recipe_inventory.open() as stream:
        recipes = {r["id"]: r for r in map(json.loads, stream)}
    result = review(args.database, recipes, json.loads(args.saved_benchmark.read_text())["cases"])
    args.output.write_text(json.dumps(result, indent=2, ensure_ascii=False) + "\n")
    print(result["label_review"], result["summary"])
