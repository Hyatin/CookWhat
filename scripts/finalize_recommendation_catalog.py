"""Build the final semantic catalog as an independent SQLite copy."""
import argparse
from contextlib import closing
import json
from pathlib import Path
import shlex
import shutil
import sqlite3

from scripts.apply_reviewed_catalog_semantics import sha

SOURCE_SHA = "521aefff2410569c8b9614e0052a0b51cad5495d2448f3a2c3b0b9c63eff4316"
SAFE_TEMPERATURES = "https://www.foodsafety.gov/food-safety-charts/safe-minimum-internal-temperatures"
RESTORED = {
    202: {"onion": "REQUIRED", "carrot": "REQUIRED", "parsley": "REQUIRED",
          "cabbage": "CORE", "potato": "REQUIRED",
          "tomato_paste": "SEASONING", "olive_oil": "SEASONING",
          "cooking_oil": "SEASONING", "salt": "SEASONING", "black_pepper": "SEASONING",
          "water": "REQUIRED", "harbin_smoked_sausage": "REQUIRED"},
    214: {"ground_pork": "CORE", "chives": "CORE", "egg_white": "REQUIRED", "scallion": "REQUIRED",
          "ginger": "REQUIRED", "oyster_sauce": "SEASONING", "light_soy_sauce": "SEASONING"},
    227: {"chicken": "CORE", "egg": "CORE", "rice": "OPTIONAL", "vinegar": "SEASONING"},
    289: {"tiny_dried_shrimp": "REQUIRED", "scallion": "REQUIRED", "salt": "SEASONING",
          "sesame_oil": "SEASONING", "soy_sauce": "OPTIONAL"},
    292: {"water": "REQUIRED"},
    298: {"egg": "CORE", "cooking_oil": "SEASONING"},
}
# Text revisions follow the cooking method already described in each recipe.
HEAT_CHECKS = {
    (214, 25): ("After the last boil, reduce the heat and continue cooking until the centre of a dumpling reaches 71°C. Lift out the cooked dumplings.",
                "最后一次水开后转小火，继续煮至饺子馅中心达到 71°C，再捞出。"),
    (227, 5): ("Check that the centre of the chicken loaf reaches 74°C with a food thermometer. Continue cooking if needed, then remove and slice to serve.",
               "用食品温度计确认鸡肉饼中心达到 74°C。如未达到，继续加热，再取出切片上桌。"),
    (289, 11): ("Before serving, check that the egg custard has reached 71°C in the centre and at another spot. Heat further if needed.",
                "上桌前检查蛋羹中心及另一处是否均达到 71°C。如未达到，继续加热。"),
    (292, 6): ("Transfer to a saucepan and gently heat while stirring until the egg soup reaches 71°C. Serve immediately.",
               "倒入小锅，边搅拌边小火加热，直到蛋汤达到 71°C，立即上桌。"),
    (298, 7): ("Continue stir-frying until the pork and egg mixture reaches 71°C, then transfer to a plate and serve.",
               "继续翻炒至猪肉与鸡蛋混合物达到 71°C，再装盘上桌。"),
}


def add_requirement(db, recipe, ingredient, role):
    order = db.execute("SELECT COALESCE(MAX(sort_order),0)+1 FROM recipe_ingredients WHERE recipe_id=?",
                       (recipe,)).fetchone()[0]
    importance = {"CORE": 5, "REQUIRED": 4, "SEASONING": 2, "OPTIONAL": 1}[role]
    db.execute("INSERT INTO recipe_ingredients(recipe_id,ingredient_id,role,sort_order,importance) VALUES (?,?,?,?,?)",
               (recipe, ingredient, role, order, importance))


def finish(source, output, decisions):
    if sha(source) != SOURCE_SHA or output.exists():
        raise ValueError("Unexpected source database or existing target")
    work = output.with_suffix(".building.sqlite")
    if work.exists():
        raise FileExistsError(work)
    shutil.copyfile(source, work)
    changes = {}
    try:
        with closing(sqlite3.connect(work)) as db:
            db.execute("PRAGMA foreign_keys=ON")
            with db:
                for recipe, foods in RESTORED.items():
                    for ingredient, role in foods.items():
                        if role:
                            add_requirement(db, recipe, ingredient, role)
                db.execute("UPDATE recipe_ingredients SET ingredient_id='canned_tomatoes' "
                           "WHERE recipe_id=202 AND ingredient_id='tomato'")
                db.executemany("INSERT INTO recipe_equipment(recipe_id,equipment_id,relation) VALUES (?,'pot','REQUIRED')",
                               [(202,), (292,)])
                db.execute("UPDATE recipe_ingredients SET role='REQUIRED',importance=4 "
                           "WHERE recipe_id=202 AND ingredient_id='beef' AND role='OPTIONAL'")
                for (recipe, number), (en, zh) in HEAT_CHECKS.items():
                    for locale, text in (("en", en), ("zh-CN", zh)):
                        count = db.execute("UPDATE recipe_step_texts SET instruction=? WHERE locale=? AND step_id IN "
                                           "(SELECT id FROM recipe_steps WHERE recipe_id=? AND step_number=?)",
                                           (text, locale, recipe, number)).rowcount
                        if count != 1:
                            raise ValueError(f"Unmatched bilingual step: {recipe}, {number}, {locale}")
                applicability = {rid for (rid,) in db.execute(
                    "SELECT v.id FROM recipe_variants v WHERE v.status='active' AND NOT EXISTS "
                    "(SELECT 1 FROM recipe_ingredients i WHERE i.recipe_id=v.id AND i.role='CORE')"
                )} | {rid for rid, ingredients in RESTORED.items() if "CORE" in ingredients.values()}
                for line in decisions.read_text().splitlines():
                    fields = shlex.split(line, comments=True)
                    if not fields:
                        continue
                    rid, foods = int(fields[0]), fields[1:]
                    if rid in changes:
                        raise ValueError(f"Duplicate decision: {rid}")
                    if foods[0] == "-":
                        changes[rid] = {"disposition": foods[1], "core": []}
                        continue
                    for food in foods:
                        count = db.execute("UPDATE recipe_ingredients SET role='CORE',importance=5 "
                                           "WHERE recipe_id=? AND ingredient_id=? AND role IN ('REQUIRED','CORE','SEASONING')",
                                           (rid, food)).rowcount
                        if count == 0:
                            raise ValueError(f"Missing reviewed ingredient: {rid}, {food}")
                    changes[rid] = {"disposition": "core_assigned", "core": foods}
                if set(changes) != applicability - {74}:
                    raise ValueError(f"Review coverage mismatch: {set(changes) ^ (applicability - {74})}")
                if db.execute("PRAGMA integrity_check").fetchone() != ("ok",) or db.execute("PRAGMA foreign_key_check").fetchone():
                    raise ValueError("SQLite integrity check failed")
                assert db.execute("SELECT count(*) FROM recipe_variants WHERE status='active'").fetchone() == (2855,)
                assert db.execute("SELECT count(*) FROM ingredients").fetchone() == (1181,)
        work.chmod(0o444)
        work.replace(output)
    finally:
        work.unlink(missing_ok=True)
    return {"source_sha256": SOURCE_SHA, "candidate_sha256": sha(output), "roles": changes,
            "restored_requirements": RESTORED, "heat_checks": SAFE_TEMPERATURES,
            "updated_steps": sorted(HEAT_CHECKS)}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("report", type=Path)
    parser.add_argument("--decisions", type=Path, default=Path("data/mappings/legacy_recipe_core_review.txt"))
    args = parser.parse_args()
    args.report.write_text(json.dumps(finish(args.source, args.output, args.decisions), ensure_ascii=False, indent=2) + "\n")
