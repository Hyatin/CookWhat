"""One-way build from the exact frozen release into a new private SQLite file."""

import argparse
import hashlib
import json
import os
import shutil
import sqlite3
from pathlib import Path

BASE = "4d06ff4d85291583aca60a0414a5b59fd38a29e7c239d319733b74474dd92b50"
# Each change requires both the pinned source and the listed instruction evidence.
# Existing quantities and original text stay intact. Added items have unknown amounts
# except for measures explicitly attached to a food in the instructions.
REVIEW = {
    3356: ("bacon", {"CORE": "bacon"}),
    5302: ("head of garlic", {"CORE": "garlic"}),
    6197: ("toss carrots", {"CORE": "carrot"}),
    6945: (
        "pepperoni slices",
        {"CORE": "flash:c5b5d0c7ca5854cd6e49ae72", "OPTIONAL": "salt"},
    ),
    11982: ("pita rounds", {"CORE": "pita_bread", "OPTIONAL": "salt black_pepper"}),
    12370: ("beat whites", {"CORE": "egg_white", "SEASONING": "cooking_oil"}),
    12921: ("heads of garlic", {"CORE": "garlic"}),
    12976: ("spinach", {"CORE": "spinach", "SEASONING": "食用植物油 sesame_oil"}),
    15451: ("scrub the potatoes", {"CORE": "flash:00764e763640d4ef58a8a764"}),
    16250: (
        "1 cup roasted almonds",
        {"CORE": "roasted_almonds", "SEASONING": "食用植物油"},
    ),
    17012: ("shoyu", {"CORE": "japanese_soy_sauce"}),
    20598: (
        "balsamic vinegar",
        {"CORE": "potato", "SEASONING": "balsamic_vinegar salt pepper"},
    ),
    22835: (
        "鸡翅中",
        {
            "CORE": "鸡翅中",
            "REQUIRED": "flour starch",
            "SEASONING": "garlic scallion ginger cilantro oyster_sauce 鸡精 cooking_wine cooking_oil",
            "OPTIONAL": "chili_powder",
        },
    ),
    22862: ("汤圆拿出来解冻", {"CORE": "速冻汤圆"}),
}
MEASURES = {
    (12921, "garlic"): (6, "head"),
    (16250, "roasted_almonds"): (1, "cup"),
    (16250, "salt"): (0.125, "teaspoon"),
    (16250, "食用植物油"): (3, "tablespoon"),
    (22835, "cilantro"): (2, "根"),
}
HOLD = {
    "non_food": [4514, 10737, 21106],
    "popping_corn_not_generic_corn": [4125, 5940, 9566, 15364],
    "specific_product_or_cut_unresolved": [
        3374,
        4348,
        5173,
        6558,
        7910,
        7991,
        8255,
        8356,
        8682,
        14939,
        16705,
        17833,
        20290,
    ],
    "incomplete_or_ambiguous_formula": [
        4173,
        6977,
        8130,
        8548,
        9178,
        10048,
        10612,
        12363,
        14190,
        16075,
        20839,
    ],
    "multi_part_or_unresolved_components": [22041, 23324, 24281, 24875, 24901, 26099],
}
HELD = {rid for group in HOLD.values() for rid in group}
# Their food mappings are sound but the frozen equipment catalog has no
# slow cooker or grill. Retain the corrections without advertising availability.
UNSUPPORTED_TOOLS = {12921, 15451}
QUARANTINE = HELD | UNSUPPORTED_TOOLS
TOOLS = {
    3356: "oven",
    5302: "oven",
    6197: "oven",
    6945: "microwave",
    11982: "oven",
    12370: "oven",
    15451: "microwave",
    16250: "food_processor",
    17012: "saucepan",
    20598: "oven",
}
UNITS = {
    "cups": "cup",
    "tablespoons": "tablespoon",
    "teaspoons": "teaspoon",
    "ml": "mL",
}
WEIGHT = {"CORE": 5, "REQUIRED": 4, "SEASONING": 2, "OPTIONAL": 1}
GAPS = """SELECT id FROM recipe_variants WHERE status='active' AND id NOT IN
(SELECT recipe_id FROM recipe_ingredients WHERE role IN ('CORE','REQUIRED'))"""


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def validate(db):
    if (
        db.execute("PRAGMA integrity_check").fetchall() != [("ok",)]
        or db.execute("PRAGMA foreign_key_check").fetchone()
    ):
        raise ValueError("integrity")
    if db.execute(GAPS).fetchone():
        raise ValueError("remaining unanchored recipes")
    if {
        r[0]
        for r in db.execute("SELECT id FROM recipe_variants WHERE status='quarantined'")
    } & (HELD | REVIEW.keys()) != QUARANTINE:
        raise ValueError("quarantine mismatch")
    for rid, (_, roles) in REVIEW.items():
        rows = set(
            db.execute(
                "SELECT ingredient_id,role FROM recipe_ingredients WHERE recipe_id=?",
                (rid,),
            )
        )
        if not all(
            (item, role) in rows
            for role, items in roles.items()
            for item in items.split()
        ):
            raise ValueError(f"review mismatch {rid}")


def apply(db):
    q = db.execute
    if (
        len(HELD | REVIEW.keys()) != 51
        or HELD & REVIEW.keys()
        or {r[0] for r in q(GAPS)} != HELD | REVIEW.keys()
    ):
        raise ValueError("unexpected review population")
    for rid, (marker, roles) in REVIEW.items():
        raw = json.loads(
            q(
                "SELECT raw_json FROM phase_ii_frozen_recipe WHERE recipe_id=?", (rid,)
            ).fetchone()[0]
        )
        if marker not in " ".join(raw["steps"]).casefold():
            raise ValueError(f"missing evidence {rid}")
        pos = q(
            "SELECT max(sort_order) FROM recipe_ingredients WHERE recipe_id=?", (rid,)
        ).fetchone()[0]
        for role, items in roles.items():
            for item in items.split():
                changes = q(
                    "UPDATE recipe_ingredients SET role=?,importance=? WHERE recipe_id=? AND ingredient_id=?",
                    (role, WEIGHT[role], rid, item),
                ).rowcount
                if changes == 0:
                    pos += 1
                    q(
                        "INSERT INTO recipe_ingredients(recipe_id,ingredient_id,role,importance,sort_order) VALUES(?,?,?,?,?)",
                        (rid, item, role, WEIGHT[role], pos),
                    )
                elif changes != 1:
                    raise ValueError(f"ambiguous row {rid}")
    for (rid, item), (amount, unit) in MEASURES.items():
        if (
            q(
                "UPDATE recipe_ingredients SET quantity=?,unit=? WHERE recipe_id=? AND ingredient_id=? AND unit IS NULL AND (quantity IS NULL OR quantity=?)",
                (amount, unit, rid, item, amount),
            ).rowcount
            != 1
        ):
            raise ValueError(f"measure mismatch {rid}")
    for rid, tool in TOOLS.items():
        if not q(
            "UPDATE recipe_equipment SET relation='REQUIRED' WHERE recipe_id=? AND equipment_id=?",
            (rid, tool),
        ).rowcount:
            q(
                "INSERT INTO recipe_equipment(recipe_id,equipment_id,relation) VALUES(?,?,'REQUIRED')",
                (rid, tool),
            )
    db.executemany(
        "UPDATE recipe_variants SET status='quarantined' WHERE id=?",
        [(rid,) for rid in sorted(QUARANTINE)],
    )
    return {
        old: q("UPDATE recipe_ingredients SET unit=? WHERE unit=?", (new, old)).rowcount
        for old, new in UNITS.items()
    }


def build(source: Path, target: Path):
    if digest(source) != BASE:
        raise ValueError("unapproved input")
    with (
        source.open("rb") as src,
        open(
            target, "xb", opener=lambda path, flags: os.open(path, flags, 0o600)
        ) as dst,
    ):
        shutil.copyfileobj(src, dst)
    if digest(target) != BASE:
        raise ValueError("copy failed")
    db = sqlite3.connect(target)
    try:
        db.execute("PRAGMA foreign_keys=ON")
        with db:
            db.execute("BEGIN IMMEDIATE")
            units = apply(db)
            validate(db)
    finally:
        db.close()
    print(
        json.dumps(
            {
                "repaired": len(REVIEW),
                "active_repairs": len(REVIEW.keys() - QUARANTINE),
                "held": len(QUARANTINE),
                "units": units,
                "sha256": digest(target),
            }
        )
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("source", type=Path)
    parser.add_argument("target", type=Path)
    args = parser.parse_args()
    build(args.source, args.target)
