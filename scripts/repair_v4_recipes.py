"""Repair bilingual V4 drafts against the reviewed ontology and build a candidate."""
import argparse
from collections import Counter, defaultdict
from contextlib import closing
from copy import deepcopy
from decimal import Decimal
import json
from pathlib import Path
import re
import sqlite3

from build_v4_release import (
    NUMBERS, digest, file_digest, insert_name, name_index, normalize,
    publish_reviewed, readonly, read_rows, verify_manifest, write_jsonl,
)

ROOT = Path(__file__).resolve().parents[1]
CUISINES = {"german": ("德国菜", "German"), "british": ("英国菜", "British"),
            "bulgarian": ("保加利亚菜", "Bulgarian"), "indian": ("印度菜", "Indian"),
            "czech": ("捷克菜", "Czech"), "polish": ("波兰菜", "Polish"),
            "american": ("美国菜", "American"), "korean": ("韩国菜", "Korean"),
            "spanish": ("西班牙菜", "Spanish"), "thai": ("泰国菜", "Thai"), "swiss": ("瑞士菜", "Swiss"),
            "middle_eastern": ("中东菜", "Middle Eastern"), "mexican": ("墨西哥菜", "Mexican"), "portuguese": ("葡萄牙菜", "Portuguese")}
EQUIPMENT = {"grater": ("擦丝器", "Grater"), "steaming_mold": ("耐热蒸模", "Heatproof steaming mold"),
             "baking_dish": ("耐热焗盘", "Oven-safe baking dish"), "cake_tin": ("蛋糕模", "Cake tin"), "mixing_bowl": ("搅拌碗", "Mixing bowl"),
             "mortar": ("研钵和研杵", "Mortar and pestle"), "freezer": ("冷冻柜", "Freezer"),
             "refrigerator": ("冰箱", "Refrigerator"),
             "ice_cream_maker": ("冰淇淋机", "Ice cream maker")}
ALLERGENS = {
    "almond": ("杏仁", "almonds"), "pine_nut": ("松子", "pine nuts"),
    "oats": ("燕麦，请核对麸质交叉接触标签", "oats; check labels for gluten cross-contact"),
    "walnut": ("核桃", "walnuts"), "barley": ("含麸质的大麦", "barley (contains gluten)"),
    "egg": ("蛋", "egg"), "spice_label": ("混合香料过敏原以标签为准", "check the spice blend for allergens"),
    "pastry_label": ("酥皮可能含奶或蛋", "pastry may contain milk or egg"),
    "hazelnut": ("榛子", "hazelnuts"),
    "wine_label": ("葡萄酒可能含亚硫酸盐", "wine may contain sulfites"),
    "cashew": ("腰果", "cashews"),
    "milk": ("牛奶", "milk"), "soy": ("大豆", "soy"), "sesame": ("芝麻", "sesame"),
    "peanut": ("花生", "peanuts"), "celery": ("芹菜", "celery"), "mustard": ("芥末", "mustard"),
    "wheat": ("小麦", "wheat"), "sulfites_possible": ("醋可能含亚硫酸盐", "vinegar may contain sulfites"),
    "wheat_possible": ("酱油可能含小麦", "soy sauce may contain wheat"),
    "stock_label": ("高汤可能含芹菜、小麦或其他过敏原", "stock may contain celery, wheat or other allergens"),
}
UNITS = {
    "毫米": ("length", 1), "mm": ("length", 1), "厘米": ("length", 10), "cm": ("length", 10),
    "秒": ("time", 1), "seconds": ("time", 1), "second": ("time", 1),
    "分钟": ("time", 60), "minutes": ("time", 60), "minute": ("time", 60),
    "小时": ("time", 3600), "hours": ("time", 3600), "hour": ("time", 3600),
    "克": ("mass", 1), "g": ("mass", 1), "千克": ("mass", 1000), "kg": ("mass", 1000),
    "毫升": ("volume", 1), "ml": ("volume", 1), "升": ("volume", 1000), "l": ("volume", 1000),
    "°c": ("temperature", 1),
}
EN_NUMERALS = dict(zip(("zero", "one", "two", "three", "four", "five", "six", "seven", "eight",
                        "nine", "ten", "eleven", "twelve"), range(13), strict=True))
EN_NUMERALS_PATTERN = re.compile(r"\b(?:" + "|".join(EN_NUMERALS) + r")\b", re.I)

REFERENCE_ALIASES = {}
for line in (ROOT / "data/mappings/v4-reference-aliases.tsv").read_text().splitlines():
    if line and not line.startswith("#"):
        zh, en, code = line.split("|")
        REFERENCE_ALIASES[normalize(zh), normalize(en)] = code

REFERENCE_FORMS = {}
for line in (ROOT / "data/mappings/v4-reference-forms.tsv").read_text().splitlines():
    if line and not line.startswith("#"):
        key, zh, en, code = line.split("|")
        REFERENCE_FORMS[key, normalize(zh), normalize(en)] = code


def number_words(text, locale):
    if locale == "en":
        text = re.sub(r"\b(?:a|the final) (minute|tablespoon)\b", r"1 \1", text, flags=re.I)
        text = re.sub(r"\ba quarter\b", "1/4", text, flags=re.I)
        text = re.sub(r"\bone-third\b", "1/3", text, flags=re.I)
        return EN_NUMERALS_PATTERN.sub(lambda m: str(EN_NUMERALS[m[0].lower()]), text)
    text = text.replace("两三", "2–3").replace("八成", "80%").replace("八分满", "80%")
    return re.sub(r"[一二两三四五六七八九十](?=个|小?时|分钟|团|份|次|道|卷|端)",
                  lambda m: str("零一二三四五六七八九十".index(m[0].replace("两", "二"))), text)


MEASUREMENT = re.compile(r"(\d+(?:\.\d+)?)\s*(" + "|".join(sorted(UNITS, key=len, reverse=True))
                         + r")(?![a-zA-Z])", re.I)


def measurement_signature(text):
    values = Counter()
    for number, unit in MEASUREMENT.findall(text):
        category, factor = UNITS[unit.lower()]
        values[category, Decimal(number) * factor] += 1
    remainder = Counter(Decimal(n) for n in NUMBERS.findall(MEASUREMENT.sub("", text)))
    return values, remainder


def repairs(draft, mapping, overrides, pairs, approval):
    row = deepcopy(draft)
    resolved = {}
    mapping_issues = []
    items = {i["ref"]: i for i in row["ingredients"]}
    for ref, item in items.items():
        key = item.get("ingredient_catalog_id")
        code = mapping.get(key) if key else overrides.get((row["draft_id"], ref))
        zh_en = item["name_zh"], item["name_en"]
        if code:
            # Match both languages against the confirmed vocabulary, not a
            # term from one language that happens to refer to another food.
            known = all(normalize(name) in {normalize(label) for label in pairs[code][i]}
                        for i, name in enumerate(zh_en))
            alias = REFERENCE_ALIASES.get(tuple(normalize(name) for name in zh_en)) == code
            if not (known or alias or (key is not None and zh_en == pairs["catalog"].get(key))):
                code = None
        form = REFERENCE_FORMS.get((key, *map(normalize, zh_en)))
        if form:
            if form not in pairs:
                raise ValueError(f"Unknown reviewed reference form: {form}")
            code = form
        if code:
            resolved[ref] = code
        else:
            mapping_issues.append({"ref": ref, "catalog_id": key, "zh": zh_en[0], "en": zh_en[1]})
    used = {ref for step in row["steps"] for ref in step["ingredient_refs"]}
    missing_before = sorted(items.keys() - used)
    ref_edits = []
    numbers = []
    for step in row["steps"]:
        order = str(step["order"])
        source_zh, source_en = step["text_zh"], step["text_en"]
        if order in approval.get("edits", {}):
            step["text_zh"], step["text_en"] = approval["edits"][order]
        replacement = approval.get("replace_refs", {}).get(order)
        if replacement is not None:
            step["ingredient_refs"] = replacement.copy()
        additions = set(approval.get("refs", {}).get(order, []))
        # Only annotate an ingredient automatically when both language names
        # are explicitly present in an existing step.
        for ref in missing_before:
            item = items[ref]
            zh, en = item["name_zh"], item["name_en"]
            canonical = resolved.get(ref)
            zh_names, en_names = pairs[canonical] if canonical else (set(), set())
            zh_other = {i["name_zh"] for other, i in items.items() if other != ref}
            if any(term in step["text_zh"] and not any(
                term in other and term != other and other in step["text_zh"] for other in zh_other
            ) for term in {zh, *zh_names} if term) and any(
                re.search(r"(?<![\w-])" + re.escape(term) + r"(?:s|es)?(?![\w-])", step["text_en"], re.I)
                for term in {en, *en_names}
            ):
                additions.add(ref)
        new_refs = sorted(additions - set(step["ingredient_refs"]))
        if new_refs:
            step["ingredient_refs"].extend(new_refs)
            ref_edits.append({"step": step["order"], "refs": new_refs})
        if Counter(NUMBERS.findall(source_zh)) != Counter(NUMBERS.findall(source_en)):
            normalized_zh = number_words(source_zh, "zh-CN")
            normalized_en = number_words(source_en, "en")
            zh_signature, en_signature = measurement_signature(normalized_zh), measurement_signature(normalized_en)
            if (source_zh, source_en) != (step["text_zh"], step["text_en"]):
                decision = "reviewed_revision"
            elif zh_signature == en_signature:
                decision = ("equivalent_number_words" if (normalized_zh, normalized_en) != (source_zh, source_en)
                            else "equivalent_measurement")
            else:
                decision = "needs_semantic_comparison"
            numbers.append({"step": step["order"], "zh": source_zh, "en": source_en, "decision": decision})
    used = {ref for step in row["steps"] for ref in step["ingredient_refs"]}
    return row, resolved, mapping_issues, missing_before, sorted(items.keys() - used), ref_edits, numbers


def approve(db, raw, row, resolved, catalog, decision):
    cuisine = decision["cuisine"]
    if cuisine in CUISINES:
        db.execute("INSERT OR IGNORE INTO cuisines(id,parent_id) VALUES (?,'international')", (cuisine,))
        insert_name(db, "cuisine_names", "cuisine_id", cuisine, *CUISINES[cuisine])
    for code in decision["equipment"]:
        if code in EQUIPMENT:
            db.execute("INSERT OR IGNORE INTO equipment VALUES (?)", (code,))
            insert_name(db, "equipment_names", "equipment_id", code, *EQUIPMENT[code])
    if set(resolved) != {i["ref"] for i in row["ingredients"]}:
        raise ValueError("reviewed draft still has unresolved food")
    roles = {i["ref"]: ("CORE" if i["ref"] in decision["core"] else
                       "SEASONING" if i["ref"] in decision.get("seasoning", []) else
                       i["role"] if i["role"] in {"OPTIONAL", "GARNISH"} else "REQUIRED")
             for i in row["ingredients"]}
    if "title_en" in decision:
        row["name_en"] = decision["title_en"]
        catalog = dict(catalog, name_en=decision["title_en"])
    allergens = [ALLERGENS[key] for key in decision["allergens"]]
    timing = row["estimated_total_min_range"]
    approval = {
        "source_sha256": decision["source_sha256"], "review_basis": "Bilingual operation, references, amounts, tools and allergens checked",
        "roles": roles, "cuisine": cuisine, "equipment_ids": decision["equipment"],
        "new_ingredients": {}, "ingredients": resolved, "steps": row["steps"],
        "notes_zh": "原创家庭适配配方，未经厨房试做。预计用时 %d–%d 分钟。" % tuple(timing)
                    + ("过敏原：" + "、".join(a[0] for a in allergens) + "。请核对包装标签。" if allergens else ""),
        "notes_en": "Original home adaptation, not kitchen-tested. Estimated time %d–%d minutes. " % tuple(timing)
                    + ("Allergens: " + "; ".join(a[1] for a in allergens) + ". Check package labels." if allergens else ""),
    }
    approval["equivalent_number_steps"] = decision.get("equivalent_number_steps", [])
    if decision.get("keep_notes"):
        for locale in ("zh", "en"):
            approval[f"notes_{locale}"] += " " + row[f"notes_{locale}"]
    if decision.get("existing_dish"):
        approval["existing_dish"] = decision["existing_dish"]
    return publish_reviewed(db, raw, row, catalog, approval)


def build(db, package, output, previous):
    decisions = json.loads((ROOT / "data/i18n/v4-ontology-recipe-review.json").read_text())
    numeric = json.loads((ROOT / "data/i18n/v4-numeric-repairs.json").read_text())
    old = {r["draft_id"]: r for r in read_rows(previous)}
    maps = read_rows(output / "catalog-mapping.jsonl")
    mapping = {r["catalog_id"]: r["canonical_id"] for r in maps if r["canonical_id"]}
    overrides = {(r["draft_id"], r["ref"]): r["canonical_id"] for r in read_rows(output / "reference-overrides.jsonl")}
    pairs = defaultdict(lambda: (set(), set()))
    pairs["catalog"] = {r["catalog_id"]: (r["zh"], r["en"]) for r in maps}
    for key, locale, text in db.execute("SELECT ingredient_id,locale,name FROM ingredient_names"):
        if locale in {"zh-CN", "en"}:
            pairs[key][locale == "en"].add(text.casefold().strip())
    catalog = {r["catalog_id"]: r for r in read_rows(package / "recipe_catalog.jsonl")}
    staged = []
    repaired = []
    pending_duplicates = []
    outcomes = {}
    names = name_index(db, "dish_names", "dish_id")
    for raw in (package / "recipe_drafts_zh_en.jsonl").read_bytes().splitlines():
        draft = json.loads(raw)
        key = draft["draft_id"]
        old_row = old[key]
        if old_row["decision"] != "quarantined":
            outcomes[key] = old_row
            continue
        decision = decisions.get(key, {})
        numeric_review = numeric.get(key, {})
        source_hash = digest(raw)
        for review in (decision, numeric_review):
            if review and review["source_sha256"] != source_hash:
                raise ValueError(f"Stale editorial review for {key}")
        edit_review = dict(decision, edits={**numeric_review.get("edits", {}), **decision.get("edits", {})})
        row, resolved, unmapped, missing_before, missing, ref_edits, numbers = repairs(
            draft, mapping, overrides, pairs, edit_review
        )
        result = {"draft_id": key, "name_zh": row["name_zh"], "source_sha256": digest(raw),
                  "previous_flags": old_row["reasons"], "unmapped": unmapped,
                  "missing_before": missing_before, "missing_after": missing,
                  "reference_edits": ref_edits, "numeric_review": numbers,
                  "decision": "quarantined"}
        outcomes[key] = result
        if decision.get("duplicate_of"):
            pending_duplicates.append((result, decision))
            continue
        if decision:
            db.execute("SAVEPOINT one_recipe")
            try:
                entry = catalog[row["catalog_ids"][0]]
                target_names = [entry["name_zh"], decision.get("title_en", entry["name_en"])]
                if decision.get("variant_of") or decision.get("legacy_recipe_id"):
                    parent = decision.get("legacy_recipe_id")
                    if parent is None:
                        parent = outcomes[decision["variant_of"]]["recipe_id"]
                    dish, = db.execute("SELECT dish_id FROM recipe_variants WHERE id=? AND status='active'",
                                       (parent,)).fetchone()
                    result["recipe_id"] = approve(db, raw, row, resolved, entry, dict(decision, existing_dish=dish))
                    result["decision"] = "independent_variant"
                else:
                    if any(names.get(normalize(name)) for name in target_names):
                        raise ValueError("existing dish title requires an explicit merge decision")
                    result["recipe_id"] = approve(db, raw, row, resolved, entry, decision)
                    result["decision"] = "revised_and_added"
                    for name in target_names:
                        names[normalize(name)].add(entry["catalog_id"])
            except (ValueError, KeyError, sqlite3.IntegrityError) as error:
                db.execute("ROLLBACK TO one_recipe")
                result["blocker"] = str(error)
            finally:
                db.execute("RELEASE one_recipe")
        if result["decision"] == "quarantined":
            if "blocker" not in result:
                blockers = []
                if unmapped:
                    blockers.append("ingredient identification")
                if missing:
                    blockers.append("ingredient use in bilingual steps")
                if "dish_or_variant_similarity_review" in old_row["reasons"]:
                    blockers.append("dish and variant identity")
                blockers.append("recipe semantic and equipment gate")
                result["blocker"] = "; ".join(blockers)
        if ref_edits or any(n["decision"] == "reviewed_revision" for n in numbers):
            repaired.append({"draft_id": key, "source_sha256": digest(raw), "steps": row["steps"]})
        if unmapped or missing or numbers or decision:
            staged.append(result)
    db.execute("""CREATE TABLE IF NOT EXISTS recipe_draft_merge (
        draft_id TEXT PRIMARY KEY, source_content_hash TEXT NOT NULL, recipe_id INTEGER NOT NULL
        REFERENCES recipe_variants(id), reason TEXT NOT NULL
    )""")
    for result, decision in pending_duplicates:
        target = outcomes[decision["duplicate_of"]].get("recipe_id")
        if target:
            db.execute("INSERT OR IGNORE INTO recipe_draft_merge VALUES (?,?,?,?)",
                       (result["draft_id"], result["source_sha256"], target, decision["reason"]))
            result.update(decision="merged_duplicate", recipe_id=target, reason=decision["reason"])
        else:
            result["blocker"] = "canonical merge target did not pass"
        staged.append(result)
    return list(outcomes.values()), staged, repaired


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("package", "output", "previous_ledger"):
        parser.add_argument(name, type=Path)
    args = parser.parse_args()
    verify_manifest(args.package)
    base = args.output / "catalog.sqlite"
    target = args.output / "cookwhat-v4-repaired.sqlite"
    scratch = args.output / "recipe-building.sqlite"
    scratch.touch(exist_ok=False)
    try:
        with closing(readonly(base)) as source, closing(sqlite3.connect(scratch)) as db:
            source.backup(db)
            db.execute("PRAGMA foreign_keys=ON")
            with db:
                ledger, diagnostics, repaired = build(db, args.package, args.output, args.previous_ledger)
                if db.execute("PRAGMA integrity_check").fetchall() != [("ok",)] or db.execute("PRAGMA foreign_key_check").fetchone():
                    raise ValueError("Invalid candidate SQLite")
                report = {
                    "decisions": Counter(row["decision"] for row in ledger),
                    "drafts_with_mapping_problem_after": sum(bool(r["unmapped"]) for r in diagnostics),
                    "drafts_with_missing_refs_after": sum(bool(r["missing_after"]) for r in diagnostics),
                    "numeric_step_decisions": Counter(n["decision"] for r in diagnostics for n in r["numeric_review"]),
                    "active_recipes": db.execute("SELECT count(*) FROM recipe_variants WHERE status='active'").fetchone()[0],
                    "active_dishes": db.execute("SELECT count(DISTINCT dish_id) FROM recipe_variants WHERE status='active'").fetchone()[0],
                    "production_released": False,
                }
        report["candidate_sha256"] = file_digest(scratch)
        write_jsonl(args.output / "repair-ledger.jsonl", ledger)
        write_jsonl(args.output / "repair-diagnostics.jsonl", diagnostics)
        write_jsonl(args.output / "repaired-staging.jsonl", repaired)
        (args.output / "repair-report.json").write_text(json.dumps(report, indent=2) + "\n")
        scratch.replace(target)
        print(json.dumps(report, indent=2))
    finally:
        scratch.unlink(missing_ok=True)


if __name__ == "__main__":
    main()
