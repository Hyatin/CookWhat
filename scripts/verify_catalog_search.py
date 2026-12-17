"""Audit localized exact-name resolution without changing stable ingredient IDs."""
import argparse
from collections import Counter
import json
from pathlib import Path

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from backend.app.domain.ingredient_search import IngredientCatalog


def audit(database, inventory):
    db = create_engine("sqlite:///" + database.resolve().as_uri() + "?mode=ro&uri=true")
    with Session(db) as session:
        catalog = IngredientCatalog(session)
    totals = Counter()
    failures = []
    for row in map(json.loads, inventory.open()):
        identifier = row["id"]
        canonical = catalog.compatibility.get(identifier, identifier)
        for language, terms in row["names"].items():
            for term in set(terms):
                for locale in ("zh-CN", "en"):
                    result = catalog.search(term, locale)
                    returned = [r["id"] for r in result["items"]]
                    outcome = ("unique" if returned == [canonical] else "ambiguous"
                               if canonical in returned else "different_or_missing")
                    totals[f"{language}:{locale}:{outcome}"] += 1
                    if outcome != "unique":
                        failures.append({"ingredient_id": identifier, "canonical_id": canonical,
                                         "term": term, "term_language": language, "ui_locale": locale,
                                         "outcome": outcome, "returned": returned})
    return {"totals": totals, "review": failures}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("database", type=Path)
    parser.add_argument("ingredient_inventory", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    report = audit(args.database, args.ingredient_inventory)
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
    print(dict(report["totals"]))
