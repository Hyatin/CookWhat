"""Apply the V4 ingredient review to a separate SQLite candidate."""
import argparse
from collections import Counter, defaultdict
from contextlib import closing
import json
from pathlib import Path
import sqlite3

from build_v4_release import file_digest, insert_name, normalize, readonly, read_rows, verify_manifest, write_jsonl

ROOT = Path(__file__).resolve().parents[1]
COMPATIBILITY = {"黄油": "butter", "中筋面粉": "all_purpose_flour", "蒜": "garlic", "姜": "ginger", "八角": "star_anise"}
DUTCH = {"salt": "zout", "garlic": "knoflook", "ginger": "gember", "egg": "kippenei",
         "corn_starch": "maïzena", "sesame_oil": "sesamolie", "bell_pepper": "paprika",
         "butter": "boter", "unsalted_butter": "ongezouten boter", "荷兰豆": "peultjes",
         "garlic_powder": "knoflookpoeder", "culinary_leek": "prei", "apple": "appel", "lemon_juice": "citroensap"}


def review_rows():
    for line in (ROOT / "data/mappings/v4-ingredient-review.tsv").read_text().splitlines():
        if line and not line.startswith("#"):
            fields = line.split("|")
            yield fields + [""] * (5 - len(fields))


def apply(db, root):
    drafts = read_rows(root / "recipe_drafts_zh_en.jsonl")
    catalog = {row["catalog_id"]: row for row in read_rows(root / "ingredient_catalog.jsonl")}
    reviewed = {(normalize(zh), normalize(en)): (code, parent, label)
                for zh, en, code, parent, label in review_rows()}
    counts = Counter(i.get("ingredient_catalog_id") for row in drafts for i in row["ingredients"])
    affected = Counter(key for row in drafts for key in {i.get("ingredient_catalog_id") for i in row["ingredients"]})
    names = defaultdict(set)
    codes = {code for code, in db.execute("SELECT id FROM ingredients")}
    for locale, name, code in db.execute("SELECT locale,name,ingredient_id FROM ingredient_names"):
        names[locale, normalize(name)].add(COMPATIBILITY.get(code, code))
    mapped = {}
    report = []
    pending = []
    for key, count in sorted(counts.items(), key=lambda item: (-item[1], item[0] or "")):
        if key is None:
            continue
        item = catalog[key]
        zh, en = item["name_zh"], item["name_en"]
        pair = normalize(zh), normalize(en)
        decision = reviewed.get(pair)
        both = names["zh-CN", pair[0]] & names["en", pair[1]]
        code = parent = corrected = None
        if decision:
            code, parent, corrected = decision
        elif len(both) == 1 and both != {"leek"}:
            code = next(iter(both))
        record = {"catalog_id": key, "uses": count, "affected_drafts": affected[key], "zh": zh, "en": en,
                  "canonical_id": code.lstrip("+") if code else None,
                  "decision": "reviewed" if decision else "exact_bilingual" if code else "unresolved"}
        report.append(record)
        if not code:
            continue
        mapped[key] = record["canonical_id"]
        if code.startswith("+"):
            pending.append((code[1:], parent, zh, corrected or en))
    while pending:
        for code, parent, zh, en in pending[:]:
            if parent and parent not in codes:
                continue
            if code not in codes:
                db.execute("INSERT INTO ingredients VALUES (?,?,?)", (code, parent or None, "2026-12-06"))
                insert_name(db, "ingredient_names", "ingredient_id", code, zh, en)
                codes.add(code)
            pending.remove((code, parent, zh, en))
        if pending and all(parent not in codes for _, parent, _, _ in pending):
            raise ValueError(f"Unresolved parent IDs: {pending}")
    db.execute("UPDATE ingredients SET parent_id='chives' WHERE id='leek' AND parent_id IS NULL")
    # Preserve the legacy ID behind its historical Chinese meaning. A separate
    # culinary_leek ID handles recipes that actually call for Western leek.
    db.execute("UPDATE ingredient_names SET name='Yellow garlic chives' "
               "WHERE ingredient_id='leek' AND locale='en' AND is_primary=1 AND name='Leek'")
    for record in report:
        key = record["canonical_id"]
        if not key:
            continue
        if key not in codes:
            raise ValueError(f"Unknown reviewed standard ID {key}")
        row = reviewed.get((normalize(record["zh"]), normalize(record["en"])))
        en = row[2] if row and row[2] else record["en"]
        aliases = [("zh-CN", record["zh"], 0), ("en", en, 0)]
        if key == "garlic_powder":
            aliases.append(("zh-CN", "蒜粉", 0))
        if key in DUTCH:
            aliases.append(("nl", DUTCH[key], 0))
        insert_name(db, "ingredient_names", "ingredient_id", key, None, None, aliases)
    db.execute("""CREATE TABLE IF NOT EXISTS ingredient_canonical_compatibility (
        legacy_id TEXT PRIMARY KEY REFERENCES ingredients(id),
        canonical_id TEXT NOT NULL REFERENCES ingredients(id)
    )""")
    for old, new in COMPATIBILITY.items():
        db.execute("INSERT OR IGNORE INTO ingredient_canonical_compatibility VALUES (?,?)", (old, new))
        for left, right in ((old, new), (new, old)):
            db.execute("INSERT OR IGNORE INTO substitutions(from_ingredient_id,to_ingredient_id,quality,ratio) "
                       "VALUES (?,?,'EQUIVALENT','1:1')", (left, right))
            if db.execute("SELECT quality,context FROM substitutions WHERE from_ingredient_id=? AND to_ingredient_id=?",
                          (left, right)).fetchone() != ("EQUIVALENT", None):
                raise ValueError(f"Compatibility conflicts with an existing substitution: {left} / {right}")
    for code, name in (("microwave", "微波炉"), ("rice_cooker", "电饭煲")):
        db.execute("UPDATE equipment_names SET name=? WHERE equipment_id=? AND locale='zh-CN' AND name=? AND is_primary=1",
                   (name, code, code))
    db.execute("""CREATE TABLE IF NOT EXISTS recipe_source_review (
        recipe_id INTEGER PRIMARY KEY REFERENCES recipe_variants(id), status TEXT NOT NULL, note TEXT NOT NULL
    )""")
    db.execute("""INSERT OR IGNORE INTO recipe_source_review
        SELECT id,'legacy_unrecorded','Inherited seed recipe. External source and license were not recorded.'
        FROM recipe_variants WHERE source_id IS NULL""")
    missing = [{"draft_id": row["draft_id"], "ref": i["ref"], "canonical_id": "荷兰豆"}
               for row in drafts for i in row["ingredients"] if not i.get("ingredient_catalog_id")
               and normalize(i["name_zh"]) == "荷兰豆" and normalize(i["name_en"]) == "snowpeas"]
    return drafts, mapped, report, missing


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("baseline", "package", "output"):
        parser.add_argument(name, type=Path)
    args = parser.parse_args()
    verify_manifest(args.package)
    args.output.mkdir(parents=True, exist_ok=True)
    target = args.output / "catalog.sqlite"
    if target.resolve() == args.baseline.resolve():
        parser.error("Use a separate candidate directory")
    scratch = args.output / "ontology-building.sqlite"
    scratch.touch(exist_ok=False)
    try:
        with closing(readonly(args.baseline)) as base, closing(sqlite3.connect(scratch)) as db:
            base.backup(db)
            db.execute("PRAGMA foreign_keys=ON")
            with db:
                drafts, mapped, report, missing = apply(db, args.package)
                if db.execute("PRAGMA integrity_check").fetchall() != [("ok",)] or db.execute("PRAGMA foreign_key_check").fetchone():
                    raise ValueError("Invalid candidate SQLite")
                total = db.execute("SELECT count(*) FROM ingredients").fetchone()[0]
        write_jsonl(args.output / "catalog-mapping.jsonl", report)
        write_jsonl(args.output / "reference-overrides.jsonl", missing)
        target_result = {"source_sha256": file_digest(args.baseline), "candidate_sha256": file_digest(scratch),
                         "referenced_catalog_ids": len(report), "mapped_catalog_ids": len(mapped),
                         "mapped_reference_count": sum(row["uses"] for row in report if row["canonical_id"]),
                         "reference_overrides": len(missing), "canonical_ingredients": total, "drafts": len(drafts)}
        (args.output / "ontology-report.json").write_text(json.dumps(target_result, indent=2) + "\n")
        scratch.replace(target)
        print(json.dumps(target_result, indent=2))
    finally:
        scratch.unlink(missing_ok=True)


if __name__ == "__main__":
    main()
