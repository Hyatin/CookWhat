"""Read-only release gate for the Phase II snapshot. Outputs aggregates only."""

import argparse
import hashlib
import sqlite3
from pathlib import Path


def check(path: Path) -> None:
    with path.open("rb") as stream:
        checksum = hashlib.file_digest(stream, "sha256").hexdigest()
    print("sha256", checksum)
    if checksum != "4d06ff4d85291583aca60a0414a5b59fd38a29e7c239d319733b74474dd92b50":
        raise SystemExit("Unexpected snapshot")
    db = sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)
    with db:
        if (
            db.execute("PRAGMA integrity_check").fetchall() != [("ok",)]
            or db.execute("PRAGMA foreign_key_check").fetchone()
        ):
            raise SystemExit("Invalid catalog")
        for table in (
            "ingredients",
            "dishes",
            "recipe_variants",
            "recipe_ingredients",
            "phase_ii_ingredient_alias",
        ):
            print(table, db.execute(f"SELECT count(*) FROM {table}").fetchone()[0])
        for sql in (
            "SELECT status,count(*) FROM recipe_variants GROUP BY status",
            "SELECT role,count(*),sum(quantity IS NULL),sum(quantity<=0),sum(quantity IS NOT NULL AND unit IS NULL) FROM recipe_ingredients GROUP BY role",
            "SELECT count(*) FROM (SELECT recipe_id,ingredient_id FROM recipe_ingredients GROUP BY 1,2 HAVING count(*)>1)",
            "SELECT count(*) FROM (SELECT lower(trim(label)) FROM phase_ii_ingredient_alias GROUP BY 1 HAVING count(distinct ingredient_id)>1)",
            "SELECT count(*) FROM recipe_variants WHERE id NOT IN (SELECT recipe_id FROM recipe_ingredients WHERE role IN ('CORE','REQUIRED'))",
            "SELECT count(*) FROM recipe_variants WHERE id NOT IN (SELECT recipe_id FROM recipe_ingredients WHERE role='CORE')",
            "EXPLAIN QUERY PLAN SELECT * FROM recipe_ingredients WHERE recipe_id=1",
        ):
            print(sql, db.execute(sql).fetchall())
    db.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("database", type=Path)
    check(parser.parse_args().database)
