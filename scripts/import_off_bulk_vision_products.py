"""Generate a physically separate ODbL catalog from a pinned bulk Parquet export."""
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import sqlite3

from backend.app.vision.hybrid import gtin

COUNTRIES = set(("netherlands germany france belgium luxembourg united-kingdom austria switzerland "
                 "spain italy portugal poland denmark sweden china japan south-korea singapore thailand "
                 "vietnam taiwan malaysia").split())
REGIONS = {"en:" + c for c in COUNTRIES}
PRIORITY_FAMILIES = set(("dairies meats seafood canned-foods sauces seasonings cereals-and-potatoes "
                         "flours pastas plant-based-foods frozen-foods cheeses condiments plant-based-beverages "
                         "legumes-and-their-products soybean-products").split())
PARENT_TAGS = {"en:" + x for x in PRIORITY_FAMILIES}
COLUMNS = ["code", "product_name", "countries_tags", "categories_tags", "allergens_tags",
           "ingredients_text", "traces_tags", "obsolete"]


def run(args):
    from contextlib import closing
    import pyarrow as pa
    import pyarrow.compute as pc
    import pyarrow.parquet as pq

    mapping = json.loads(args.mapping.read_text())
    food_ids = {row["id"] for row in map(json.loads, args.ingredients.open())}
    assert set(mapping.values()) <= food_ids, set(mapping.values()) - food_ids
    source = pq.ParquetFile(args.parquet)
    if args.output.exists():
        raise FileExistsError(args.output)
    temp = args.output.with_suffix(".building")
    counts = Counter(scanned=args.resume_after)
    region_values = pa.array(sorted(REGIONS))
    category_values = pa.array(sorted(PARENT_TAGS | mapping.keys()))
    already = temp.exists()
    if already != bool(args.resume_after):
        raise ValueError("An existing partial database requires the recorded resume offset")
    start_group = 0
    skipped = 0
    while skipped < args.resume_after and start_group < source.num_row_groups:
        skipped += source.metadata.row_group(start_group).num_rows
        start_group += 1
    if skipped != args.resume_after:
        raise ValueError("Resume offset must be on a source row group boundary")
    with closing(sqlite3.connect(temp)) as db, db:
        if already and db.execute("PRAGMA integrity_check").fetchone()!=("ok",):
            raise ValueError("Partial database failed integrity check")
        db.execute("PRAGMA journal_mode=WAL")
        db.execute("PRAGMA synchronous=NORMAL")
        db.executescript("""
        CREATE TABLE IF NOT EXISTS products (gtin TEXT PRIMARY KEY, source_code TEXT NOT NULL, ingredient_id TEXT,
           product_name TEXT NOT NULL, multilingual_names TEXT NOT NULL, countries TEXT NOT NULL,
           categories TEXT NOT NULL, ingredient_mapping_status TEXT NOT NULL, reviewed INTEGER NOT NULL,
           ingredient_labels TEXT NOT NULL, allergens_declared TEXT NOT NULL, traces_declared TEXT NOT NULL,
           allergen_evidence_status TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS source_metadata (key TEXT PRIMARY KEY, value TEXT NOT NULL);
        """)
        db.executemany("INSERT OR REPLACE INTO source_metadata VALUES (?,?)", (
            ("publisher", "Open Food Facts"), ("license", "ODbL-1.0"),
            ("license_url", "https://opendatacommons.org/licenses/odbl/1-0/"),
            ("source_url", args.source_url), ("merge_policy", "Separate from CookWhat public recipe catalog"),
            ("product_url_template", "https://world.openfoodfacts.org/product/{source_code}"),
        ))
        for batch in source.iter_batches(batch_size=8192, columns=COLUMNS, use_threads=True,
                                         row_groups=list(range(start_group,source.num_row_groups))):
            staged = []
            counts["scanned"] += batch.num_rows
            country_column = batch.column("countries_tags")
            country_indices = pc.unique(pc.filter(pc.list_parent_indices(country_column),
                pc.is_in(pc.list_flatten(country_column), value_set=region_values)))
            regional = batch.take(country_indices)
            categories_column = regional.column("categories_tags")
            category_indices = pc.unique(pc.filter(pc.list_parent_indices(categories_column),
                pc.is_in(pc.list_flatten(categories_column), value_set=category_values)))
            for row in regional.take(category_indices).to_pylist():
                countries = set(row["countries_tags"] or ()) & REGIONS
                tags = set(row["categories_tags"] or ())
                matches = {mapping[tag] for tag in tags & mapping.keys()}
                if not countries or row["obsolete"] or not (tags & PARENT_TAGS or matches):
                    continue
                code = row["code"] or ""
                identifier = gtin(code)
                names = {x["lang"]:x["text"].strip() for x in row["product_name"] or ()
                         if x["lang"] and (x["text"] or "").strip()}
                if not identifier or not names:
                    continue
                name = names.get("main") or names.get("en") or next(iter(names.values()))
                item = next(iter(matches)) if len(matches) == 1 else None
                state = "category_candidate" if item else "ambiguous" if matches else "unmapped"
                if code == "5449000000996":
                    item, state = "可口可乐", "reviewed"
                ingredients = row["ingredients_text"] or []
                allergens = row["allergens_tags"] or []
                traces = row["traces_tags"] or []
                evidence = "source_label_claimed" if allergens or traces else "unknown"
                staged.append((identifier, code, item, name, json.dumps(names,ensure_ascii=False),
                               json.dumps(sorted(countries)), json.dumps(sorted(tags)), state, int(state=="reviewed"),
                               json.dumps(ingredients,ensure_ascii=False), json.dumps(allergens), json.dumps(traces), evidence))
            db.executemany("INSERT OR IGNORE INTO products VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)", staged)
            if counts["scanned"] % 262144 < 8192:
                db.execute("INSERT OR REPLACE INTO source_metadata VALUES ('checkpoint_rows',?)",(str(counts["scanned"]),))
                db.commit()
                print(counts["scanned"], flush=True)
        db.execute("CREATE INDEX IF NOT EXISTS product_ingredient_candidates ON products(ingredient_id)")
        db.execute("CREATE INDEX IF NOT EXISTS product_mapping_status ON products(ingredient_mapping_status)")
        counts.update(dict(db.execute("SELECT ingredient_mapping_status,COUNT(*) FROM products GROUP BY ingredient_mapping_status")))
        by_country = dict(db.execute("SELECT value,COUNT(*) FROM products,json_each(products.countries) GROUP BY value"))
        evidence_counts = dict(db.execute("SELECT allergen_evidence_status,COUNT(*) FROM products GROUP BY allergen_evidence_status"))
        assert db.execute("PRAGMA integrity_check").fetchone()==("ok",)
        db.commit()
        db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    temp.replace(args.output)
    with args.parquet.open("rb") as stream:
        checksum = hashlib.file_digest(stream, "sha256").hexdigest()
    stats = {"counts":counts,"countries_unique_gtin_membership":by_country,"allergen_evidence":evidence_counts,
             "source_url":args.source_url,"source_sha256":checksum}
    args.output.with_suffix(".summary.json").write_text(json.dumps(stats,indent=2)+"\n")
    print(stats,flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("parquet", "mapping", "ingredients", "output"):
        parser.add_argument(name, type=Path)
    parser.add_argument("--source-url", required=True)
    parser.add_argument("--resume-after", type=int, default=0)
    run(parser.parse_args())
