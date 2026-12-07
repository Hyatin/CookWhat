"""Build the separate ODbL product index from reviewed GTIN mappings and source responses."""
import argparse
from contextlib import closing
import json
from pathlib import Path
import sqlite3

from backend.app.vision.hybrid import gtin


def build(mapping, source, taxonomy, output):
    classes = {row["ingredient_id"] for row in json.loads(taxonomy.read_text())["classes"]}
    records = []
    for row in json.loads(mapping.read_text()):
        code, key = row["code"], row["ingredient_id"]
        if not gtin(code) or key not in classes or row["license"] != "ODbL-1.0":
            raise ValueError(f"Unverified product mapping: {code}")
        raw = json.loads((source / f"{code}.json").read_text())
        if raw.get("status") != 1 or raw["product"].get("code") != code or not raw["product"].get("product_name"):
            raise ValueError(f"Product source mismatch: {code}")
        records.append((gtin(code), key, raw["product"]["product_name"], row["source"], row["license"], 1))
    with closing(sqlite3.connect(output)) as db, db:
        db.execute("CREATE TABLE products (gtin TEXT PRIMARY KEY, ingredient_id TEXT NOT NULL, "
                   "product_name TEXT NOT NULL, source TEXT NOT NULL, license TEXT NOT NULL, reviewed INTEGER NOT NULL)")
        db.executemany("INSERT INTO products VALUES (?,?,?,?,?,?)", records)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("mapping", "source", "taxonomy", "output"):
        parser.add_argument(name, type=Path)
    args = parser.parse_args()
    build(args.mapping, args.source, args.taxonomy, args.output)
