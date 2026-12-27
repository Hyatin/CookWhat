"""Reproduce RC2 using only the verified private RC1 catalog and reviewed IDs."""

import json
import os
import shutil
import sqlite3
import sys
from pathlib import Path

from scripts.catalog_143 import WEIGHT, digest, validate
from scripts.food_rc2 import BASE

PATCH = Path(__file__).resolve().parents[1] / "data/maintenance/food-143.json"


def build(source, target):
    if (
        digest(source) != BASE
        or digest(PATCH)
        != "c44342940122f15fe0180cfa22331ee7afd1d1049f49d4a5154a2d4f9c4d3938"
    ):
        raise ValueError("input mismatch")
    rows = json.loads(PATCH.read_text())
    with (
        source.open("rb") as src,
        open(target, "xb", opener=lambda p, f: os.open(p, f, 0o600)) as dst,
    ):
        shutil.copyfileobj(src, dst)
    if digest(target) != BASE:
        raise ValueError("copy mismatch")
    db = sqlite3.connect(target)
    try:
        with db:
            q = db.execute
            q("PRAGMA foreign_keys=ON")
            q("BEGIN IMMEDIATE")
            for i, key, role in rows:
                pos = q(
                    "select max(sort_order)+1 from recipe_ingredients where recipe_id=?",
                    (i,),
                ).fetchone()[0]
                if q(
                    "select 1 from recipe_ingredients where recipe_id=? and ingredient_id=?",
                    (i, key),
                ).fetchone():
                    raise ValueError(i)
                q(
                    "insert into recipe_ingredients(recipe_id,ingredient_id,role,importance,sort_order) values(?,?,?,?,?)",
                    (i, key, role, WEIGHT[role], pos),
                )
            validate(db)
    finally:
        db.close()
    print(digest(target))


if __name__ == "__main__":
    build(*map(Path, sys.argv[1:]))
