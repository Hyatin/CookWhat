"""Export active recipe context and exact source text keyed by stable IDs."""
import argparse
import json
from pathlib import Path
import sqlite3

from build_bilingual_candidate import names_for


def export(db):
    db.row_factory = sqlite3.Row
    for row in db.execute("SELECT * FROM recipe_variants WHERE status='active' ORDER BY id"):
        recipe = dict(row)
        recipe["dish_names"] = names_for(db, "dish_names", "dish_id", row["dish_id"])
        recipe["variant_names"] = names_for(db, "recipe_variant_names", "recipe_id", row["id"])
        recipe["ingredients"] = [
            dict(item) for item in db.execute("""
            SELECT i.*, n.name AS zh, t.quantity_text, t.notes,
                   e.quantity_text AS en_quantity, e.notes AS en_notes
            FROM recipe_ingredients i
            LEFT JOIN ingredient_names n ON n.ingredient_id=i.ingredient_id AND n.locale='zh-CN' AND n.is_primary=1
            LEFT JOIN recipe_ingredient_texts t ON t.recipe_ingredient_id=i.id AND t.locale='zh-CN'
            LEFT JOIN recipe_ingredient_texts e ON e.recipe_ingredient_id=i.id AND e.locale='en'
            WHERE i.recipe_id=? ORDER BY i.sort_order,i.id""", (row["id"],))
        ]
        recipe["steps"] = [
            dict(step) for step in db.execute("""
            SELECT s.*, t.instruction, t.tips, e.instruction AS en_instruction, e.tips AS en_tips
            FROM recipe_steps s
            LEFT JOIN recipe_step_texts t ON t.step_id=s.id AND t.locale='zh-CN'
            LEFT JOIN recipe_step_texts e ON e.step_id=s.id AND e.locale='en'
            WHERE s.recipe_id=? ORDER BY s.step_number,s.id""", (row["id"],))
        ]
        recipe["equipment"] = [
            dict(tool) for tool in db.execute("""
            SELECT e.*, n.name AS zh FROM recipe_equipment e
            LEFT JOIN equipment_names n ON n.equipment_id=e.equipment_id AND n.locale='zh-CN' AND n.is_primary=1
            WHERE e.recipe_id=? ORDER BY e.equipment_id""", (row["id"],))
        ]
        yield recipe


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("database", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    with sqlite3.connect(args.database.resolve().as_uri() + "?mode=ro", uri=True) as db:
        with args.output.open("w") as stream:
            for task in export(db):
                stream.write(json.dumps(task, ensure_ascii=False) + "\n")


if __name__ == "__main__":
    main()
