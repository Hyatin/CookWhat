"""One sequential pass. Private intermediate, never commit source text."""

import csv
import io
import json
import os
import sqlite3
import sys
import zipfile
from pathlib import Path

csv.field_size_limit(8000000)
db = sqlite3.connect(Path(sys.argv[1]).resolve().as_uri() + "?mode=ro", uri=True)
wanted = {
    str(d["source_id"]): i
    for i, s in db.execute("select recipe_id,raw_json from phase_ii_frozen_recipe")
    if (d := json.loads(s))["source"] == "foodcom"
}
db.close()
with (
    zipfile.ZipFile(sys.argv[2]) as z,
    z.open("recipes.csv") as f,
    open(sys.argv[3], "x", opener=lambda p, flags: os.open(p, flags, 0o600)) as out,
):
    for row in csv.DictReader(io.TextIOWrapper(f, encoding="utf-8-sig")):
        if row["RecipeId"] in wanted:
            print(
                json.dumps(
                    [
                        wanted[row["RecipeId"]],
                        row["RecipeIngredientParts"],
                        row["RecipeIngredientQuantities"],
                        row["RecipeInstructions"],
                    ]
                ),
                file=out,
            )
with (
    zipfile.ZipFile(sys.argv[4]) as z,
    z.open("RAW_recipes.csv") as f,
    open(
        sys.argv[3] + ".research", "x", opener=lambda p, flags: os.open(p, flags, 0o600)
    ) as out,
):
    for row in csv.DictReader(io.TextIOWrapper(f, encoding="utf-8-sig")):
        if row["id"] in wanted:
            print(
                json.dumps([wanted[row["id"]], row["ingredients"], row["steps"]]),
                file=out,
            )
