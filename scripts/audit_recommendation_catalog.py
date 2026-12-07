"""Read-only inventory of every ingredient, active recipe, and match relation."""
import argparse
from collections import Counter, defaultdict
from contextlib import closing
import hashlib
import json
from pathlib import Path
import sqlite3
import unicodedata


def normalize(text):
    return " ".join(unicodedata.normalize("NFKC", text).casefold().split())


def inventory(database, output):
    output.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(database.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        db.row_factory = sqlite3.Row
        foods = {r["id"]: dict(r, names={}, active_recipe_count=0)
                 for r in db.execute("SELECT id,parent_id FROM ingredients")}
        aliases = defaultdict(set)
        for row in db.execute("SELECT ingredient_id,locale,name FROM ingredient_names"):
            key, locale, name = row
            foods[key]["names"].setdefault(locale, []).append(name)
            aliases[locale, normalize(name)].add(key)
        recipes = {r["id"]: dict(r, ingredients=[], tools=[], step_counts={}, names={})
                   for r in db.execute("""SELECT v.id,v.dish_id,d.cuisine_id,v.source_path,v.prep_minutes,v.cook_minutes,
                                          v.difficulty FROM recipe_variants v JOIN dishes d ON d.id=v.dish_id
                                          WHERE v.status='active'""")}
        for rid, locale, name in db.execute("""SELECT v.id,n.locale,n.name FROM recipe_variants v
                                              JOIN dish_names n ON n.dish_id=v.dish_id
                                              WHERE v.status='active' AND n.is_primary=1"""):
            recipes[rid]["names"][locale] = name
        for row in db.execute("""SELECT i.recipe_id,i.ingredient_id,i.role,i.importance,i.quantity,i.unit
                                 FROM recipe_ingredients i JOIN recipe_variants v ON v.id=i.recipe_id
                                 WHERE v.status='active' ORDER BY i.recipe_id,i.sort_order"""):
            recipes[row["recipe_id"]]["ingredients"].append(dict(row))
        for row in db.execute("""SELECT e.recipe_id,e.equipment_id,e.relation,e.requirement_group
                                 FROM recipe_equipment e JOIN recipe_variants v ON v.id=e.recipe_id
                                 WHERE v.status='active'"""):
            recipes[row["recipe_id"]]["tools"].append(dict(row))
        for rid, locale, count in db.execute("""SELECT s.recipe_id,t.locale,count(*) FROM recipe_steps s
                                               JOIN recipe_step_texts t ON t.step_id=s.id
                                               JOIN recipe_variants v ON v.id=s.recipe_id WHERE v.status='active'
                                               GROUP BY s.recipe_id,t.locale"""):
            recipes[rid]["step_counts"][locale] = count
        compatibility = [dict(r) for r in db.execute("SELECT * FROM ingredient_canonical_compatibility")] if db.execute(
            "SELECT 1 FROM sqlite_master WHERE name='ingredient_canonical_compatibility'").fetchone() else []
        substitutions = [dict(r) for r in db.execute("SELECT * FROM substitutions ORDER BY id")]
        cycles = []
        for key in foods:
            chain = set()
            parent = key
            while parent in foods and parent not in chain:
                chain.add(parent)
                parent = foods[parent]["parent_id"]
            if parent in chain:
                cycles.append(key)
        role_counts = Counter()
        for recipe in recipes.values():
            requirements = recipe["ingredients"]
            used = {r["ingredient_id"] for r in requirements}
            for ingredient in used:
                foods[ingredient]["active_recipe_count"] += 1
            counts = Counter(r["role"] for r in requirements)
            role_counts.update(counts)
            recipe["review_flags"] = [
                flag for flag, condition in (
                    ("no_core", not counts["CORE"]),
                    ("no_ingredients", not requirements),
                    ("no_equipment", not recipe["tools"]),
                    ("unknown_total", recipe["prep_minutes"] is None or recipe["cook_minutes"] is None),
                    ("unequal_or_missing_bilingual_steps", not recipe["step_counts"].get("en")
                     or recipe["step_counts"].get("en") != recipe["step_counts"].get("zh-CN")),
                    ("repeated_ingredient", len(used) != len(requirements)),
                ) if condition
            ]
        for food in foods.values():
            food["review_flags"] = [
                flag for flag, condition in (
                    ("missing_zh", not food["names"].get("zh-CN")),
                    ("missing_en", not food["names"].get("en")),
                    ("no_nl", not food["names"].get("nl")),
                    ("no_active_use", not food["active_recipe_count"]),
                    ("dangling_parent", food["parent_id"] is not None and food["parent_id"] not in foods),
                ) if condition
            ]
        with database.open("rb") as stream:
            checksum = hashlib.file_digest(stream, "sha256").hexdigest()
        report = {
            "input_sha256": checksum, "integrity": db.execute("PRAGMA integrity_check").fetchone()[0],
            "foreign_key_errors": len(db.execute("PRAGMA foreign_key_check").fetchall()),
            "ingredients": len(foods), "active_recipes": len(recipes),
            "ingredient_flags": dict(Counter(f for r in foods.values() for f in r["review_flags"])),
            "recipe_flags": dict(Counter(f for r in recipes.values() for f in r["review_flags"])),
            "roles": dict(role_counts), "cycles": cycles,
            "ambiguous_aliases": [{"locale": k[0], "normalized": k[1], "ids": sorted(values)}
                                  for k, values in sorted(aliases.items()) if len(values) > 1],
            "cuisines": dict(Counter(r["cuisine_id"] for r in recipes.values())),
            "compatibility": compatibility, "substitutions": substitutions,
        }
    for name, rows in (("ingredients", foods.values()), ("recipes", recipes.values())):
        with (output / (name + ".jsonl")).open("w") as stream:
            for row in rows:
                stream.write(json.dumps(row, ensure_ascii=False) + "\n")
    (output / "inventory.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("database", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    report = inventory(args.database, args.output)
    print({k: report[k] for k in ("ingredients", "active_recipes", "ingredient_flags", "recipe_flags")})
