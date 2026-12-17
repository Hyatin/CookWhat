"""Apply reviewed role and composition evidence to a new, checked catalog copy."""
import argparse
from contextlib import closing
import hashlib
import json
from pathlib import Path
import shutil
import sqlite3

BASE_SHA256 = "8b2ebd67d0aa7157ef73327ad7716a040c999001ef38b8eaaf7563a8a9a556c4"
# Each edit was confirmed against the bilingual title and preparation steps.
ROLES = (
    (60, "milk", "SEASONING", "CORE", "Milk constitutes the liquid base"),
    (60, "oat", "REQUIRED", "CORE", "Oats cooked in steps 2–8 define the dish"),
    (81, "milk", "SEASONING", "CORE", "250 mL of milk forms the pudding"),
    (81, "corn_starch", "SEASONING", "REQUIRED", "Starch is required to set the pudding"),
    (86, "yogurt", "SEASONING", "CORE", "Plain yogurt is incorporated into the panna cotta"),
    (118, "pasta", "REQUIRED", "CORE", "Macaroni is the base of the dish"),
    (118, "cheese", "SEASONING", "CORE", "Cheese forms the sauce even when baking is skipped"),
    (118, "milk", "SEASONING", "REQUIRED", "Milk is added in four portions to form the sauce"),
    (141, "onion", "SEASONING", "CORE", "Onion is stir-fried separately and defines the dish"),
    (141, "猪肉片", "REQUIRED", "CORE", "The pork is the main protein"),
    (209, "carrot", "OPTIONAL", "CORE", "Carrot is fried with the mince and defines the filling"),
    (209, "egg", "OPTIONAL", "REQUIRED", "The method incorporates egg in the pancake batter"),
    (256, "onion", "SEASONING", "CORE", "Sliced onion is stirred into the eggs"),
    (256, "egg", "REQUIRED", "CORE", "Egg constitutes the base of the dish"),
)


FOLLOWUP_SHA256 = "78c6c10f33e7a7946b53221e7deca23c37ff9f035cd1dc40de5f4671276784e1"
FOLLOWUP_ROLES = tuple(
    (recipe, food, "REQUIRED", "CORE", evidence)
    for recipe, food, evidence in (
        (77, "taro", "Taro is both the title ingredient and the pieces cooked in the method."),
        (193, "millet", "Millet is the grain simmered into porridge."),
        (204, "enoki", "Enoki is the named mushroom cooked in the soup."),
        (244, "黄瓜", "The cucumber is smashed and dressed as the base of the dish."),
        (258, "pumpkin", "Pumpkin is the food steamed for serving."),
        (260, "eggplant", "Eggplant is the vegetable being stir-fried."),
        (266, "winter_melon", "Winter melon is the vegetable being braised."),
        (268, "tofu", "Tofu is the ingredient cooked to form the crispy exterior."),
        (272, "celery", "Celery is the bulk vegetable; garlic is the flavoring."),
        (273, "water_spinach", "Water spinach is the bulk vegetable; garlic is the flavoring."),
        (275, "eggplant", "Eggplant is the base finished with the kabayaki-style sauce."),
        (277, "lettuce", "Lettuce is the vegetable served with oyster sauce."),
        (303, "年糕", "Rice cakes are the named starch stir-fried in the method."),
    )
)


def sha(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def build(source, target, followup=False):
    input_sha = FOLLOWUP_SHA256 if followup else BASE_SHA256
    if sha(source) != input_sha:
        raise ValueError("Unexpected source catalog")
    if target.exists():
        raise FileExistsError(target)
    scratch = target.with_suffix(".building.sqlite")
    if scratch.exists():
        raise FileExistsError(scratch)
    shutil.copyfile(source, scratch)
    changes = []
    try:
        with closing(sqlite3.connect(scratch)) as db:
            db.execute("PRAGMA foreign_keys=ON")
            with db:
                for recipe, food, old, new, reason in (FOLLOWUP_ROLES if followup else ROLES):
                    updated = db.execute("UPDATE recipe_ingredients SET role=?, importance=? "
                                         "WHERE recipe_id=? AND ingredient_id=? AND role=?",
                                         (new, {"CORE": 5, "REQUIRED": 4}[new], recipe, food, old))
                    if updated.rowcount != 1:
                        raise ValueError(f"Role evidence mismatch: {recipe}, {food}")
                    changes.append({"recipe_id": recipe, "ingredient": food, "from": old, "to": new, "evidence": reason})
                if not followup:
                    latest = db.execute("SELECT MAX(sort_order) FROM recipe_ingredients WHERE recipe_id=74").fetchone()[0]
                    added = db.execute("INSERT INTO recipe_ingredients(recipe_id,ingredient_id,role,importance,sort_order) "
                                       "VALUES (74,'dried_shrimp','REQUIRED',4,?)", (latest + 1,)).lastrowid
                    db.executemany("INSERT INTO recipe_ingredient_texts(recipe_ingredient_id,locale,notes) VALUES (?,?,?)", (
                        (added, "zh-CN", "原步骤使用开洋（干虾米），原配方未记录用量。含甲壳类。"),
                        (added, "en", "The original method uses dried shrimp. The quantity is unrecorded. Contains crustaceans."),
                    ))
                    changes.append({"recipe_id": 74, "ingredient": "dried_shrimp", "to": "REQUIRED",
                                    "evidence": "Chinese step 1 specifies 开洋 and English step 1 specifies dried shrimp."})
                    for food in ("dried_shrimp", "dried_shrimp_roe"):
                        if db.execute("UPDATE ingredients SET parent_id='shrimp' WHERE id=? AND parent_id IS NULL",
                                      (food,)).rowcount != 1:
                            raise ValueError(f"Parent evidence mismatch: {food}")
                        changes.append({"ingredient": food, "parent": "shrimp",
                                        "evidence": "Derived from shrimp. Availability matching must distinguish processing."})
                if db.execute("PRAGMA integrity_check").fetchone() != ("ok",) or db.execute("PRAGMA foreign_key_check").fetchone():
                    raise ValueError("Catalog integrity gate failed")
                assert db.execute("SELECT COUNT(*) FROM recipe_variants WHERE status='active'").fetchone() == (2855,)
                assert db.execute("SELECT COUNT(*) FROM ingredients").fetchone() == (1181,)
        scratch.chmod(0o444)
        scratch.replace(target)
    finally:
        scratch.unlink(missing_ok=True)
    return {"source_sha256": input_sha, "candidate_sha256": sha(target), "changes": changes}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("target", type=Path)
    parser.add_argument("report", type=Path)
    parser.add_argument("--followup", action="store_true")
    args = parser.parse_args()
    args.report.write_text(json.dumps(build(args.source, args.target, args.followup), ensure_ascii=False, indent=2) + "\n")
