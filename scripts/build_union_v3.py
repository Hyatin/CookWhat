"""Audit V3 root inputs and build one append-only bilingual SQLite candidate."""
import argparse
from collections import Counter, defaultdict
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import re
import sqlite3
import tempfile
import unicodedata


def read_rows(path):
    return [json.loads(line) for line in path.read_text().splitlines() if line]


def normalize(value):
    return "".join(c for c in unicodedata.normalize("NFKC", value).casefold() if c.isalnum())


def digest(data):
    return hashlib.sha256(data).hexdigest()


def bilingual(zh, en):
    return bool(zh and en and re.search(r"[\u3400-\u9fff]", zh)
                and re.search(r"[a-zA-Z]", en) and not re.search(r"[\u3400-\u9fff]", en))


CANONICAL = {
    "大蒜": "garlic", "生姜": "ginger", "双孢蘑菇": "mushroom", "黄瓜": "黄瓜", "荷兰豆": "荷兰豆",
    "小白菜": "bok_choy", "卷心菜": "cabbage", "鲜香菇": "shiitake", "甜椒": "bell_pepper",
    "去骨鸡腿肉": "chicken_thigh", "鸡胸肉": "chicken_breast",
    "鸡蛋": "egg", "猪小排": "pork_ribs", "猪里脊": "pork_loin", "牛肉": "beef",
    "生去壳虾仁": "shrimp", "硬豆腐": "tofu", "食用油": "cooking_oil",
    "白砂糖": "sugar", "玉米淀粉": "corn_starch", "小麦面粉": "all_purpose_flour",
    "黑胡椒粉": "black_pepper", "香油": "sesame_oil", "帕尔马干酪": "parmesan", "黄油": "butter",
    "烹饪奶油": "cream", "生抽": "light_soy_sauce", "老抽": "dark_soy_sauce", "水": "water",
    "熟白米饭": "rice", "洋葱": "onion", "番茄": "tomato",
}
# Specific forms stay separate when the base has no equivalent. Keep an existing
# parent for broad recommendation queries, without treating it as the subtype.
SPECIFIC = {
    "鸡小腿": "chicken", "牛腩块": "beef", "小牛肉片": "beef",
    "鲑鱼柳": "fish", "三文鱼柳": "fish", "鳕鱼腰肉": "fish", "无须鳕鱼柳": "fish", "鳟鱼柳": "fish",
    "平菇": "mushroom", "杏鲍菇": "mushroom", "大白菜": "cabbage",
    "格吕耶尔奶酪": "cheese", "意式阿尔博里奥米": "rice", "干意大利面": "pasta",
    "碎番茄罐头": None, "甜菜根（熟）": None, "无盐蔬菜高汤": None,
}
TOOLS = {
    "wok": "wok", "frying pan": "frying_pan", "heavy frying pan": "frying_pan",
    "oven-safe frying pan": "frying_pan", "wide pan": "frying_pan",
    "saucepan": "saucepan", "small saucepan": "saucepan", "heavy saucepan": "saucepan",
    "heavy pot with lid": "pot", "oven": "oven", "immersion blender": "blender",
    "large baking tray": "baking_sheet",
}
SEASONING = {"生抽", "老抽", "盐", "白砂糖", "黑胡椒粉", "食用油", "橄榄油", "香油", "干牛至", "干百里香",
             "大蒜", "生姜", "法式第戎芥末"}
ALLERGENS = {
    "soy": ("大豆", "soy"), "wheat": ("小麦", "wheat"), "wheat_possible": ("可能含小麦", "may contain wheat"),
    "crustaceans": ("甲壳类", "crustaceans"), "eggs": ("蛋", "egg"), "milk": ("奶", "milk"),
    "milk_optional": ("可选配料含奶", "milk in an optional ingredient"),
    "egg_possible_in_pasta": ("意面可能含蛋", "pasta may contain egg"),
    "mustard": ("芥末", "mustard"), "fish": ("鱼", "fish"),
    "sesame_optional": ("可选配料含芝麻", "sesame in an optional ingredient"),
    "celery": ("芹菜", "celery"), "celery_possible": ("高汤可能含芹菜", "stock may contain celery"),
}
MEAT_TEMPS = {
    "鸡": "74", "火鸡": "74", "鳕": "63", "鳟": "63", "三文鱼": "63", "虾": "63",
    "猪": "71", "牛": "71", "蛋": "71",
}


def name_index(db, table, column):
    names = defaultdict(set)
    for name, key in db.execute(f"SELECT name,{column} FROM {table} WHERE locale in ('zh-CN','en')"):
        names[normalize(name)].add(key)
    return names


def insert_name(db, table, keycol, key, zh, en, aliases=()):
    for locale, name, primary in [("zh-CN", zh, 1), ("en", en, 1), *aliases]:
        if name:
            db.execute(f"INSERT OR IGNORE INTO {table} ({keycol},locale,name,is_primary) VALUES (?,?,?,?)",
                       (key, locale, name, primary))


def resolved_ingredient(item, by_name, codes, catalog, remap):
    zh, en = item["name_zh"], item["name_en"]
    source_id = item.get("ingredient_catalog_id")
    if not source_id and (zh, en) == ("荷兰豆", "snow peas"):
        source_id = "ingredient-f530ae90343a12a3"
    source_id = remap.get(source_id, source_id)
    if not source_id or source_id not in catalog:
        raise ValueError(f"unresolved ingredient: {zh}")
    row = catalog[source_id]
    if zh not in SPECIFIC:
        direct = CANONICAL.get(zh)
        if direct:
            if direct not in codes:
                raise ValueError(f"missing production ingredient: {direct}")
            return direct, None, row
        zh_ids = by_name[normalize(zh)] | by_name[normalize(row["name_zh"])]
        en_ids = by_name[normalize(en)] | by_name[normalize(row["name_en"])]
        possible = zh_ids & en_ids or zh_ids | en_ids
        if len(possible) == 1:
            return next(iter(possible)), None, row
        if len(possible) > 1:
            raise ValueError(f"ambiguous existing ingredient: {zh}")
    return source_id, SPECIFIC.get(zh), row


def draft_review(record):
    r = deepcopy(record)
    ingredients = r["ingredients"]
    core = [i["name_zh"] for i in ingredients if i["role"] == "CORE"]
    tools = [(i["name_zh"], i["name_en"]) for i in r["equipment"]]
    if not core or not ingredients or not tools or not r["servings"]:
        raise ValueError("incomplete content")
    refs = {i["ref"] for i in ingredients}
    steps = r["steps"]
    if {x for s in steps for x in s["ingredient_refs"]} != refs or len(refs) != len(ingredients):
        raise ValueError("ingredient coverage")
    checks = Counter()
    r["allergen_candidates"] = list(dict.fromkeys(r["allergen_candidates"]))
    if any("芹" in i["name_zh"] and i["name_zh"] != "莴笋" for i in ingredients):
        r["allergen_candidates"].append("celery")
    if any("高汤" in i["name_zh"] for i in ingredients):
        r["allergen_candidates"].append("celery_possible")
    if "四季豆" in core:
        # Keep a recipe out when its boil and subsequent uses disagree.
        raise ValueError("green-bean cooking time needs recipe-level verification")
    for zh in core:
        for marker, temperature in MEAT_TEMPS.items():
            if marker in zh and (zh != "鸡蛋" or marker == "蛋") and not all(any(temperature + "°C" in s[field] for s in steps)
                                       for field in ("text_en", "text_zh")):
                raise ValueError(f"missing bilingual doneness temperature: {zh}")
    for i in ingredients:
        if not (bilingual(i["name_zh"], i["name_en"]) and i["quantity"] > 0
                and i["unit"] in {"mL", "g", "piece"}
                and i["role"] in {"CORE", "REQUIRED", "SEASONING", "OPTIONAL", "GARNISH"}):
            raise ValueError("invalid ingredient quantities or localization")
        if i.get("state_zh") or i.get("state_en"):
            if not bilingual(i["state_zh"], i["state_en"]):
                raise ValueError("unpaired preparation state")
        if i["role"] == "REQUIRED" and i["name_zh"] in SEASONING:
            i["role"] = "SEASONING"
    if not all(bilingual(*names) for names in tools):
        raise ValueError("unpaired tools")
    for j, step in enumerate(steps, 1):
        if j != step["order"] or not bilingual(step["text_zh"], step["text_en"]):
            raise ValueError("unpaired step or order")
        low, high = step["duration_min_range"]
        if not 0 <= low <= high:
            raise ValueError("invalid time range")
        for key in ("text_zh", "text_en"):
            text = step[key]
            if not any(marker in zh for zh in core for marker in MEAT_TEMPS if marker != "蛋"):
                text = text.replace("（不要冲洗生肉或生禽）", "").replace(" (do not rinse raw meat or poultry)", "")
            if not any("鱼" in zh for zh in core):
                text = text.replace("。鱼肉用勺淋汁，不要翻碎。", "。").replace(
                    " For fish, spoon tomato sauce over instead of turning.", "")
            if not any("南瓜" in zh for zh in core):
                text = text.replace("（南瓜去籽）", "").replace(" (deseed squash)", "").replace(" (deseed pumpkin)", "")
            checks["step_edit"] += text != step[key]
            step[key] = text.strip()
    lo, hi = r["estimated_total_min_range"]
    if not 0 < lo <= hi:
        raise ValueError("invalid recipe time estimate")
    # Keep estimated ranges in text. The existing schema cannot represent ranges in numeric time fields.
    allergy = [ALLERGENS[key] for key in dict.fromkeys(r["allergen_candidates"])]
    r["notes_zh"] = (
        "厨具：" + "、".join(names[0] for names in tools) + "。"
        + (("过敏原：" + "、".join(names[0] for names in allergy) + "。") if allergy else "")
        + "包装食材请核对标签。预计用时 " + f"{lo}–{hi} 分钟，以实际熟度为准。此配方未实锅验证。"
    )
    r["notes_en"] = (
        "Equipment: " + ", ".join(names[1] for names in tools) + ". "
        + (("Allergens: " + ", ".join(names[1] for names in allergy) + ". ") if allergy else "")
        + f"Check packaged ingredient labels. Estimated time: {lo}–{hi} minutes. Check actual doneness. This recipe has not been kitchen-tested."
    )
    return r, checks


def key_for_recipe(row, resolved):
    return row["method"], tuple(sorted(key for key, i in zip(resolved, row["ingredients"]) if i["role"] == "CORE"))


def publish(db, row, dish, source, relative, source_hash, resolved, *, kind="union_v3_home"):
    r = db.execute(
        """INSERT INTO recipe_variants (dish_id,variant_type,servings,source_id,source_recipe_id,source_url,
           source_revision,source_path,source_content_hash,status)
           VALUES (?,?,?,?,?,?,?,?,?,'active')""",
        (dish, kind, row["servings"], source, row["draft_id"], row.get("source_recipe_url"),
         row.get("source_revision", "union-v3"), relative, source_hash),
    ).lastrowid
    insert_name(db, "recipe_variant_names", "recipe_id", r, row["name_zh"], row["name_en"])
    unit_zh = {"piece": "个", "mL": "毫升", "g": "克"}
    for index, (item, ingredient) in enumerate(zip(row["ingredients"], resolved), 1):
        role = item["role"]
        k = db.execute(
            """INSERT INTO recipe_ingredients (recipe_id,ingredient_id,role,quantity,unit,importance,sort_order)
               VALUES (?,?,?,?,?,?,?)""",
            (r, ingredient, role, item["quantity"], item["unit"], {"CORE": 3, "REQUIRED": 2}.get(role, 1), index),
        ).lastrowid
        for locale, language in (("zh-CN", "zh"), ("en", "en")):
            unit = unit_zh[item["unit"]] if language == "zh" else item["unit"]
            quantity = f"{item['quantity']:g} {unit}"
            db.execute("INSERT INTO recipe_ingredient_texts (recipe_ingredient_id,locale,quantity_text,notes) VALUES (?,?,?,?)",
                       (k, locale, quantity, item.get("state_" + language) or None))
    for step in row["steps"]:
        k = db.execute("INSERT INTO recipe_steps (recipe_id,step_number) VALUES (?,?)", (r, step["order"])).lastrowid
        low, high = step["duration_min_range"]
        for locale, language in (("zh-CN", "zh"), ("en", "en")):
            tip = (f"本步骤约 {low}–{high} 分钟。" if language == "zh" else f"Allow about {low}–{high} minutes. ") if high else ""
            if step["order"] == 1:
                tip += row["notes_" + language]
            db.execute("INSERT INTO recipe_step_texts (step_id,locale,instruction,tips) VALUES (?,?,?,?)",
                       (k, locale, step["text_" + language], tip or None))
    for tool in sorted({TOOLS[item["name_en"]] for item in row["equipment"] if item["name_en"] in TOOLS}):
        db.execute("INSERT INTO recipe_equipment (recipe_id,equipment_id,relation) VALUES (?,?,'REQUIRED')", (r, tool))
    return r


def run(db, root, editorial):
    remap = json.loads((root / "id_map.json").read_text())
    stage = {key: {} for key in remap}
    for kind, copies in remap.items():
        for package in copies.values():
            for old, new in package.items():
                if old in stage[kind] and stage[kind][old] != new:
                    raise ValueError(f"inconsistent V3 mapping: {old}")
                stage[kind][old] = new
    ingredient_rows = {r["catalog_id"]: r for r in read_rows(root / "ingredient_catalog.jsonl")}
    recipes = {r["catalog_id"]: r for r in read_rows(root / "recipe_catalog.jsonl")}
    originals = read_rows(root / "recipe_drafts_zh_en.jsonl")
    draft_index = defaultdict(set)
    for key, row in recipes.items():
        for draft in row["direct_draft_ids"]:
            draft_index[draft].add(key)

    ingredients = name_index(db, "ingredient_names", "ingredient_id")
    dishes = name_index(db, "dish_names", "dish_id")
    ingredient_codes = {r[0] for r in db.execute("SELECT id FROM ingredients")}
    counts = Counter()
    ledger = []
    signatures = set()
    for cuisine, zh, en in (("french", "法式", "French"), ("dutch", "荷兰菜", "Dutch")):
        db.execute("INSERT OR IGNORE INTO cuisines(id,parent_id) VALUES (?,'international')", (cuisine,))
        insert_name(db, "cuisine_names", "cuisine_id", cuisine, zh, en)
    for source_name, rows in (("CookWhat V3 Union editorial recipes", originals),
                              ("Wikibooks", editorial)):
        if not rows:
            continue
        if source_name == "Wikibooks":
            url, license, attribution = ("https://www.wikibooks.org/", "CC BY-SA 4.0",
                                         "Wikibooks contributors. Adapted and translated by CookWhat under CC BY-SA 4.0. See the pinned revision and its history for author credit.")
            section = "source_adaptations"
        else:
            url, license, attribution = None, "CookWhat original editorial content", "CookWhat V3 Union editorial recipes"
            section = "structured_drafts"
        known = db.execute("SELECT id FROM recipe_sources WHERE name=?", (source_name,)).fetchone()
        source = known[0] if known else db.execute(
            "INSERT INTO recipe_sources(name,url,license,attribution) VALUES (?,?,?,?)",
            (source_name, url, license, attribution)).lastrowid
        for original in rows:
            draft = original["draft_id"]
            relative = original.get("source_path", f"recipe_drafts_zh_en.jsonl/{draft}")
            if db.execute("SELECT 1 FROM recipe_variants WHERE source_id=? AND source_path=?", (source, relative)).fetchone():
                counts["already_present"] += 1
                continue
            record = {"draft_id": draft, "section": section}
            try:
                labels = {stage["recipe"].get(i, i) for i in original["catalog_ids"]}
                if section == "structured_drafts" and labels != draft_index[draft]:
                    raise ValueError("V3 direct draft link mismatch")
                if len(labels) != 1:
                    raise ValueError("ambiguous V3 dish link")
                catalog_id = next(iter(labels))
                catalog_row = recipes[catalog_id]
                record["catalog_id"] = catalog_id
                matches_zh = dishes[normalize(catalog_row["name_zh"])]
                matches_en = dishes[normalize(catalog_row["name_en"])]
                matches = matches_zh & matches_en or matches_zh | matches_en
                if len(matches) > 1:
                    raise ValueError("ambiguous production dish match")
                if matches and section == "structured_drafts":
                    raise ValueError("existing dish requires per-variant comparison")
                row, checks = draft_review(original)
                mapped = [resolved_ingredient(i, ingredients, ingredient_codes, ingredient_rows, stage["ingredient"])
                          for i in row["ingredients"]]
                ids = [r[0] for r in mapped]
                sig = key_for_recipe(row, ids)
                if sig in signatures:
                    raise ValueError("same preparation and core combination")
                if not bilingual(catalog_row["name_zh"], catalog_row["name_en"]):
                    raise ValueError("unpaired catalog title")
            except (ValueError, KeyError) as error:
                record.update(decision="review", reason=str(error))
                counts["review"] += 1
                ledger.append(record)
                continue
            if matches:
                dish = next(iter(matches))
            else:
                dish = catalog_id
                cuisine = row.get("cuisine") or {"中国": "chinese_home"}.get(row["region_zh"],
                    "italian" if "意大利" in row["cuisine_hint_zh"] else "french")
                db.execute("INSERT INTO dishes (id,cuisine_id) VALUES (?,?)", (dish, cuisine))
                aliases = [(locale, name, 0) for locale, key in (("zh-CN", "aliases_zh"), ("en", "aliases_en"))
                           for name in catalog_row.get(key, [])]
                aliases += [("und", name, 0) for name in catalog_row.get("local_names", []) if isinstance(name, str)]
                insert_name(db, "dish_names", "dish_id", dish, catalog_row["name_zh"], catalog_row["name_en"], aliases)
            for key, parent, entry in mapped:
                if key not in ingredient_codes:
                    db.execute("INSERT INTO ingredients(id,parent_id,created_at) VALUES (?,?,datetime('now'))", (key, parent))
                    insert_name(db, "ingredient_names", "ingredient_id", key, entry["name_zh"], entry["name_en"])
                    ingredient_codes.add(key)
            variant = publish(db, row, dish, source, relative,
                              original.get("source_content_hash") or digest(json.dumps(original, sort_keys=True).encode())[:16],
                              ids, kind="union_v3_source" if section == "source_adaptations" else "union_v3_home")
            signatures.add(sig)
            counts[section] += 1
            counts.update(checks)
            ledger.append(dict(record, decision="candidate", dish_id=dish, recipe_id=variant))
    coverage = {item["catalog_id"] for item in ledger if item["decision"] == "candidate"}
    return dict(counts=counts, catalog_pending=len(recipes.keys() - coverage), ledger=ledger)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("source", "production", "candidate", "report"):
        parser.add_argument(key, type=Path)
    parser.add_argument("--editorial", type=Path)
    args = parser.parse_args()
    if args.candidate.exists() or args.candidate.resolve() == args.production.resolve():
        parser.error("Choose a new candidate database")
    args.candidate.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=args.candidate.parent) as tmp:
        path = Path(tmp) / "candidate.sqlite"
        with sqlite3.connect(args.production.resolve().as_uri() + "?mode=ro", uri=True) as base, sqlite3.connect(path) as db:
            base.backup(db)
            db.execute("PRAGMA foreign_keys=ON")
            with db:
                report = run(db, args.source, read_rows(args.editorial) if args.editorial else [])
                if db.execute("PRAGMA foreign_key_check").fetchone():
                    raise ValueError("Foreign key check failed")
                if db.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                    raise ValueError("Integrity check failed")
        path.replace(args.candidate)
    args.report.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
    print(json.dumps({key: value for key, value in report.items() if key != "ledger"}, ensure_ascii=False))


if __name__ == "__main__":
    main()
