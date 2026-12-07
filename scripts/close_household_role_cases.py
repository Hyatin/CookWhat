"""Close the saved stock/variant cases with their verified, stable semantics."""
import argparse
import json
from pathlib import Path
import sqlite3

STOCKS = {"chicken_stock", "vegetable_stock"}


def close(database, source):
    rows = []
    with sqlite3.connect(database.resolve().as_uri() + "?mode=ro", uri=True) as db, source.open() as stream:
        for record in map(json.loads, stream):
            state = record["triage"]
            if state == "supporting_role_needs_semantic_review":
                stock, = set(record["foods"]) & STOCKS
                evidence = {}
                for recipe in record["direct_recipe_evidence"]:
                    rid = recipe["id"]
                    roles = db.execute("SELECT role FROM recipe_ingredients WHERE recipe_id=? AND ingredient_id=?",
                                       (rid, stock)).fetchall()
                    if not roles:
                        raise ValueError(f"Unmatched stock {stock} in recipe {rid}")
                    evidence[rid] = [role for (role,) in roles]
                rows.append({"case": record["case"], "input": record["foods"], "disposition": "stock_is_supporting_liquid",
                             "evidence": evidence, "reason": "A stock can be an essential liquid without defining the dish's primary food."})
            elif state == "variant_selection_review":
                ids = [r["id"] for r in record["direct_recipe_evidence"]]
                if ids != [2760]:
                    raise ValueError(f"Unexpected variant review: {ids}")
                roles = {rid: db.execute("SELECT ingredient_id,role FROM recipe_ingredients WHERE recipe_id=?", (rid,)).fetchall()
                         for rid in (1340, 2760)}
                rows.append({"case": record["case"], "input": record["foods"], "disposition": "retain_variant_fold",
                             "reason": "Scallion is supporting in the second ham and egg fried rice variant. Its inclusion does not compensate for additional missing core carrot.",
                             "evidence": roles})
    if len(rows) != 57:
        raise ValueError(f"Expected 57 saved cases, got {len(rows)}")
    return rows


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("database", type=Path)
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    args.output.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in close(args.database, args.source)))
