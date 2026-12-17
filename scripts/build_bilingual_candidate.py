"""Copy an immutable catalog, apply offline translations and report coverage."""
import argparse
import hashlib
from collections import Counter
import json
import os
from pathlib import Path
import re
import sqlite3
import tempfile
import unicodedata

from draft_english_catalog import HAN, plain

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data/i18n"
INTERNAL = re.compile(r"\b(?:[a-z][a-z0-9]*_)+[a-z0-9]+\b|<unk>|\]\(", re.I)
NUMBER = re.compile(r"\d+(?:\.\d+)?")
VARIANTS = {
    "howtocook": ("原始菜谱版本", "Source recipe version"),
    "home_style": ("家常版", "Home-style version"),
    "traditional": ("传统版", "Traditional version"),
    "simplified": ("简化版", "Simplified version"),
}
NAMES = {
    "dishes": ("dish_names", "dish_id", "EXISTS (SELECT 1 FROM recipe_variants v WHERE v.dish_id=e.id AND v.status='active')"),
    "recipe_variants": ("recipe_variant_names", "recipe_id", "e.status='active'"),
    "ingredients": ("ingredient_names", "ingredient_id", "1"),
    "cuisines": ("cuisine_names", "cuisine_id", "1"),
}
TEXT = {
    "recipe_step_texts": ("step_id", "recipe_steps", ("instruction", "tips")),
    "recipe_ingredient_texts": ("recipe_ingredient_id", "recipe_ingredients", ("quantity_text", "notes")),
}


def facts(text):
    return Counter(NUMBER.findall(unicodedata.normalize("NFKC", plain(text))))


def valid(text, locale):
    if not text or not text.strip() or INTERNAL.search(text):
        return False
    return not HAN.search(text) if locale == "en" else bool(HAN.search(text))


def names_for(db, table, column, identifier):
    return dict(db.execute(f"SELECT locale,name FROM {table} WHERE {column}=? AND is_primary=1", (identifier,)))


def store_name(db, table, column, identifier, locale, value):
    if not db.execute(f"UPDATE {table} SET name=? WHERE {column}=? AND locale=? AND is_primary=1",
                      (value, identifier, locale)).rowcount:
        db.execute(f"INSERT INTO {table} ({column}, locale, name, is_primary) VALUES (?, ?, ?, 1)",
                   (identifier, locale, value))


QUANTITY = re.compile(r"(\d+(?:\.\d+)?(?:\s*[-–~～]\s*\d+(?:\.\d+)?)?)\s*([^\d]+)")
QUANTITY_UNITS = {
    "克": "g", "千克": "kg", "毫升": "mL", "升": "L",
    "g": "g", "kg": "kg", "ml": "mL", "mL": "mL", "l": "L",
    "个": "pcs", "瓣": "cloves", "根": "pcs", "片": "slices",
    "块": "pcs", "棵": "plants", "勺": "spoonfuls", "碗": "bowls",
    "杯": "cups", "段": "pieces", "小段": "short pieces",
    "茶匙": "tsp", "汤匙": "tbsp", "tsp": "tsp", "tbsp": "tbsp",
}


def quantity(source):
    match = QUANTITY.fullmatch(unicodedata.normalize("NFKC", source).strip())
    if not match:
        return None
    number, unit = match.groups()
    if unit.strip() in QUANTITY_UNITS:
        return f"{number} {QUANTITY_UNITS[unit.strip()]}"
    return None


def load_reviewed(paths):
    records = {}
    for path in paths:
        for line in path.read_text().splitlines():
            row = json.loads(line)
            key = row["section"], row["id"]
            if key in records or row["review"] != "codex_semantic":
                raise ValueError(f"{path}: duplicate or unreviewed translation for {key}")
            records[key] = row
    return records


def apply(db, drafts, overrides, approved=None):
    approved = dict(approved or {})
    zh_food = json.loads((DATA / "ingredient-zh-overrides.json").read_text())
    coverage, defects = {}, []

    def translate(source, existing, section, identifier):
        if not source:
            return existing
        key = section, identifier
        record = approved.pop(key, None)
        if record:
            if record["source_sha256"] != hashlib.sha256(source.encode()).hexdigest():
                raise ValueError(f"Stale source for {key}")
            english = record["en"]
            if not valid(english, "en") or facts(source) != facts(english):
                raise ValueError(f"Invalid translation for {key}")
            return english
        reviewed = overrides.get(source) or existing
        if not reviewed and section == "quantity_text":
            reviewed = quantity(source)
        if valid(reviewed, "en") and facts(source) == facts(reviewed):
            return reviewed
        draft = drafts.get(source)
        reason = "missing_or_residual_source"
        if valid(draft, "en"):
            reason = "unreviewed_draft" if facts(source) == facts(draft) else "printed_numbers_differ"
        defects.append([section, identifier, reason, source, draft])
        return None

    for entity, (table, column, scope) in NAMES.items():
        ids = db.execute(f"SELECT e.id FROM {entity} e WHERE {scope} ORDER BY e.id").fetchall()
        counts = Counter(total=len(ids))
        for identifier, in ids:
            known = names_for(db, table, column, identifier)
            zh = known.get("zh-CN")
            english = known.get("en")
            if entity == "ingredients" and zh in zh_food:
                if zh == "date":
                    english = "Jujube"
                zh = zh_food[zh]
            if entity == "recipe_variants" and not zh:
                variant, = db.execute("SELECT variant_type FROM recipe_variants WHERE id=?", (identifier,)).fetchone()
                zh, english = VARIANTS[variant]
            if zh and valid(plain(zh), "zh-CN"):
                store_name(db, table, column, identifier, "zh-CN", plain(zh))
                counts["zh-CN"] += 1
            else:
                defects.append([entity, identifier, "missing_chinese", zh, None])
            english = translate(zh, english, entity, identifier)
            if english:
                store_name(db, table, column, identifier, "en", english)
                counts["en"] += 1
        coverage[entity] = dict(counts)

    for table, (foreign_key, owner, columns) in TEXT.items():
        selected = ",".join("z." + name for name in columns)
        rows = db.execute(f"""SELECT z.{foreign_key}, {selected} FROM {table} z
            JOIN {owner} a ON a.id=z.{foreign_key}
            JOIN recipe_variants v ON v.id=a.recipe_id
            WHERE v.status='active' AND z.locale='zh-CN'""").fetchall()
        for column in columns:
            coverage[column] = {"total": 0, "zh-CN": 0, "en": 0}
        for key, *original in rows:
            translated = []
            existing = db.execute(
                f"SELECT {','.join(columns)} FROM {table} WHERE {foreign_key}=? AND locale='en'", (key,)
            ).fetchone() or (None,) * len(columns)
            for field, source, prior in zip(columns, original, existing, strict=True):
                if not source:
                    translated.append(None)
                    continue
                counts = coverage[field]
                counts["total"] += 1
                counts["zh-CN"] += 1
                english = translate(source, prior or (plain(source) if not HAN.search(source) else None), field, key)
                translated.append(english)
            if table == "recipe_step_texts" and translated[0] is None:
                continue
            for field, english in zip(columns, translated, strict=True):
                coverage[field]["en"] += bool(english)
            args = [key, "en", *translated]
            updates = ",".join(f"{field}=excluded.{field}" for field in columns)
            db.execute(f"""INSERT INTO {table} ({foreign_key}, locale, {','.join(columns)})
                VALUES ({','.join('?' for _ in args)})
                ON CONFLICT ({foreign_key},locale) DO UPDATE SET {updates}""", args)
    if approved:
        raise ValueError(f"Unused reviewed keys: {sorted(map(str, approved))}")
    return {"coverage": coverage, "defects": defects}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("baseline", type=Path)
    parser.add_argument("drafts", type=Path)
    parser.add_argument("candidate", type=Path)
    parser.add_argument("report", type=Path)
    parser.add_argument("--reviewed", type=Path, nargs="*", default=[])
    args = parser.parse_args()
    if args.candidate.exists():
        parser.error("Choose a new candidate database path")
    with args.drafts.open() as stream:
        drafts = dict(json.loads(row) for row in stream)
    overrides = json.loads((DATA / "english-overrides.json").read_text())
    args.candidate.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=args.candidate.parent) as temp:
        staging = Path(temp) / "catalog.sqlite"
        with sqlite3.connect(args.baseline.resolve().as_uri() + "?mode=ro", uri=True) as src:
            with sqlite3.connect(staging) as db:
                src.backup(db)
                db.execute("PRAGMA foreign_keys=ON")
                report = apply(db, drafts, overrides, load_reviewed(args.reviewed))
                assert db.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
                assert not db.execute("PRAGMA foreign_key_check").fetchall()
        # Exclusive publication also protects concurrent candidate builds.
        os.link(staging, args.candidate)
    args.report.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
    print(json.dumps(report["coverage"], ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
