"""Audit cumulative bilingual drafts and integrate reviewed catalog changes offline."""
import argparse
from collections import Counter, defaultdict
from contextlib import closing
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import re
import sqlite3
import unicodedata

NUMBERS = re.compile(r"[0-9]+(?:\.[0-9]+)?")
RISK = re.compile(
    r"鸡|鸭|鹅|肉|猪|牛|羊|鱼|虾|蟹|贝|蛋|豆|剩饭|发酵|罐藏|"
    r"\b(chicken|poultry|duck|pork|beef|lamb|fish|shrimp|crab|egg|beans?|leftover rice)\b",
    re.I,
)
NAME_TABLES = {
    "dish_names": "dish_id", "recipe_variant_names": "recipe_id",
    "ingredient_names": "ingredient_id", "cuisine_names": "cuisine_id",
    "equipment_names": "equipment_id", "recipe_step_texts": "step_id",
    "recipe_ingredient_texts": "recipe_ingredient_id",
}
CATALOG_TABLES = (
    "ingredients", "cuisines", "equipment", "recipe_sources", "ingredient_names",
    "cuisine_names", "equipment_names", "substitutions", "seasoning_profiles",
    "dishes", "dish_names", "recipe_variants", "recipe_variant_names", "recipe_steps",
    "recipe_ingredients", "recipe_equipment", "recipe_step_texts", "recipe_ingredient_texts",
)


def read_rows(path):
    return [json.loads(line) for line in path.read_text().splitlines() if line]


def normalize(value):
    return "".join(c for c in unicodedata.normalize("NFKC", value).casefold() if c.isalnum())


def digest(data):
    return hashlib.sha256(data).hexdigest()


def bilingual(zh, en):
    return bool(zh and en and re.search(r"[\u3400-\u9fff]", zh)
                and re.search(r"[a-zA-Z]", en) and not re.search(r"[\u3400-\u9fff]", en))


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


def publish(db, row, dish, source, relative, source_hash, resolved, *, equipment_ids):
    r = db.execute(
        """INSERT INTO recipe_variants (dish_id,variant_type,servings,source_id,source_recipe_id,source_url,
           source_revision,source_path,source_content_hash,status)
           VALUES (?,?,?,?,?,?,?,?,?,'active')""",
        (dish, "home_style", row["servings"], source, row["draft_id"], row.get("source_recipe_url"),
         row.get("source_revision"), relative, source_hash),
    ).lastrowid
    insert_name(db, "recipe_variant_names", "recipe_id", r, row["name_zh"], row["name_en"])
    unit_zh = {"piece": "个", "mL": "毫升", "g": "克", "slice": "片", "sheet": "张"}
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
    for tool in sorted(equipment_ids):
        db.execute("INSERT INTO recipe_equipment (recipe_id,equipment_id,relation) VALUES (?,?,'REQUIRED')", (r, tool))
    return r


def file_digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def verify_manifest(root):
    root = root.resolve()
    for line in (root / "SHA256SUMS").read_text().splitlines():
        if not line.strip():
            continue
        checksum, relative = line.split(maxsplit=1)
        path = (root / relative.removeprefix("*")).resolve()
        if not path.is_relative_to(root) or file_digest(path) != checksum:
            raise ValueError(f"Bad package manifest entry: {relative}")



def readonly(path):
    return sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)


def attach(db, name, path):
    db.execute(f"ATTACH DATABASE ? AS {name}", (path.resolve().as_uri() + "?mode=ro",))


def assert_subset(db, schema, tables):
    for table in tables:
        missing = db.execute(
            f"SELECT * FROM {schema}.{table} EXCEPT SELECT * FROM main.{table} LIMIT 1"
        ).fetchone()
        if missing:
            raise ValueError(f"{schema}.{table} contains a missing or changed row")


def apply_existing_catalog(db):
    # The V3 candidate is allowed to add records only. Use explicit inserts so
    # collisions with production IDs fail instead of overwriting canonical data.
    for table in CATALOG_TABLES:
        db.execute(f"INSERT INTO main.{table} SELECT * FROM v3.{table} "
                   f"EXCEPT SELECT * FROM main.{table}")


def apply_checkpoint(db):
    changes = {}
    for table, owner in NAME_TABLES.items():
        columns = [row[1] for row in db.execute(f"PRAGMA main.table_info({table})")]
        payload = ", ".join(f"w.{col}" for col in columns if col != "id")
        target = ", ".join(col for col in columns if col != "id")
        # Require the owner and its Chinese record to be inherited unchanged.
        changes[table] = db.execute(f"""
            INSERT INTO main.{table} ({target})
            SELECT {payload} FROM repair.{table} w
            WHERE w.locale = 'en'
              AND EXISTS (SELECT 1 FROM v3.{table} v WHERE v.{owner}=w.{owner} AND v.locale='zh-CN')
              AND NOT EXISTS (SELECT 1 FROM main.{table} m WHERE m.{owner}=w.{owner} AND m.locale='en')
        """).rowcount
    changes["step_duration"] = db.execute("""
        UPDATE recipe_steps AS s SET duration_minutes = (
            SELECT r.duration_minutes FROM repair.recipe_steps r WHERE r.id=s.id
        ) WHERE s.duration_minutes IS NULL AND EXISTS (
            SELECT 1 FROM repair.recipe_steps r JOIN v3.recipe_steps v ON v.id=r.id
            JOIN recipe_variants current ON current.id=s.recipe_id
            WHERE r.id=s.id AND r.recipe_id=s.recipe_id AND v.recipe_id=s.recipe_id
              AND r.step_number=s.step_number AND v.step_number=s.step_number
              AND current.source_id IN (2,3) AND r.duration_minutes IS NOT NULL
        )
    """).rowcount
    # Recipe-level ranges stay in the provenance file. The checkpoint's
    # post-prep midpoint includes rest and waiting, so it is not cook_minutes.
    return changes


def ingredient_candidates(db, rows):
    names = name_index(db, "ingredient_names", "ingredient_id")
    for item in rows:
        zh = names.get(normalize(item["name_zh"]), set())
        en = names.get(normalize(item["name_en"]), set())
        matches = zh & en
        decision = "matched_bilingual_exact" if len(matches) == 1 else (
            "ambiguous_or_single_locale" if zh or en else "unmapped"
        )
        yield {
            "catalog_id": item["catalog_id"], "name_zh": item["name_zh"],
            "name_en": item["name_en"], "decision": decision,
            "canonical_id": next(iter(matches)) if len(matches) == 1 else None,
            "zh_matches": sorted(zh), "en_matches": sorted(en),
            "nl_alias_candidates": item.get("aliases_nl_candidates", []),
        }


def draft_issues(row, catalog, ingredients, tools):
    issues = set()
    for zh, en in (("name_zh", "name_en"), ("description_zh", "description_en"),
                   ("notes_zh", "notes_en")):
        if not bilingual(row.get(zh), row.get(en)):
            issues.add(f"unpaired:{zh}")
    if not isinstance(row.get("servings"), int) or row["servings"] <= 0:
        issues.add("invalid_servings")
    catalog_ids = row.get("catalog_ids", [])
    if len(catalog_ids) != 1 or catalog_ids[0] not in catalog:
        issues.add("invalid_catalog_link")
    if row.get("source_recipe_url"):
        issues.add("external_license_review_required")
    refs = set()
    core = 0
    for item in row["ingredients"]:
        ref = item["ref"]
        if ref in refs:
            issues.add(f"duplicate_ref:{ref}")
        refs.add(ref)
        core += item["role"] == "CORE"
        if item["role"] not in {"CORE", "REQUIRED", "SEASONING", "OPTIONAL", "GARNISH"}:
            issues.add(f"invalid_role:{ref}")
        if not isinstance(item["quantity"], (float, int)) or not 0 < item["quantity"] < float("inf"):
            issues.add(f"invalid_quantity:{ref}")
        if item["unit"] not in {"g", "mL", "piece", "slice", "sheet"}:
            issues.add(f"unknown_unit:{ref}")
        if not bilingual(item["name_zh"], item["name_en"]):
            issues.add(f"unpaired_ingredient:{ref}")
        if (item.get("state_zh") or item.get("state_en")) and not bilingual(
            item.get("state_zh"), item.get("state_en")
        ):
            issues.add(f"unpaired_preparation:{ref}")
        mapping = ingredients.get(item.get("ingredient_catalog_id"))
        if not mapping or mapping["canonical_id"] is None:
            issues.add(f"ingredient_mapping_review:{ref}")
        elif any(normalize(item[key]) != normalize(mapping[key]) for key in ("name_zh", "name_en")):
            issues.add(f"ingredient_label_differs_from_catalog:{ref}")
    if not core:
        issues.add("missing_core")
    step_refs = set()
    for i, step in enumerate(row["steps"], 1):
        step_refs.update(step["ingredient_refs"])
        if step["order"] != i or not bilingual(step.get("text_zh"), step.get("text_en")):
            issues.add(f"invalid_step:{i}")
        if Counter(NUMBERS.findall(step["text_zh"])) != Counter(NUMBERS.findall(step["text_en"])):
            issues.add(f"printed_numbers_differ:{i}")
        if not valid_range(step.get("duration_min_range")):
            issues.add(f"invalid_step_duration:{i}")
    for ref in sorted(refs - step_refs):
        issues.add(f"unused_ref:{ref}")
    for ref in sorted(step_refs - refs):
        issues.add(f"unlisted_ref:{ref}")
    if not valid_range(row.get("estimated_total_min_range")):
        issues.add("invalid_total_duration")
    for tool in row["equipment"]:
        zh = tools.get(normalize(tool["name_zh"]), set())
        en = tools.get(normalize(tool["name_en"]), set())
        if len(zh & en) != 1:
            issues.add(f"equipment_mapping_review:{tool['name_en']}")
    return issues


def valid_range(value):
    return (isinstance(value, list) and len(value) == 2
            and all(isinstance(part, int) for part in value) and 0 <= value[0] <= value[1])


def publish_reviewed(db, raw, original, catalog_row, approval):
    if digest(raw) != approval["source_sha256"]:
        raise ValueError("reviewed content hash changed")
    if original.get("source_recipe_url") or not approval["review_basis"].strip():
        raise ValueError("missing original-content review basis")
    if not bilingual(catalog_row["name_zh"], catalog_row["name_en"]):
        raise ValueError("catalog name is not bilingual")
    row = deepcopy(original)
    for key in ("steps", "notes_zh", "notes_en"):
        row[key] = approval[key]
    mapping = {}
    codes = approval["ingredients"]
    for item in row["ingredients"]:
        ref = item["ref"]
        item["role"] = approval["roles"].get(ref, item["role"])
        item["ingredient_catalog_id"] = ref
        mapping[ref] = dict(item, canonical_id=codes[ref])
    # Equipment is independently reviewed against canonical IDs. Validate the
    # remainder of the edited draft before the first database write.
    row["equipment"] = []
    issues = draft_issues(row, {catalog_row["catalog_id"]: catalog_row}, mapping, {})
    issues.difference_update(f"printed_numbers_differ:{n}" for n in approval.get("equivalent_number_steps", []))
    if issues:
        raise ValueError(", ".join(sorted(issues)))
    if not approval["equipment_ids"]:
        raise ValueError("missing reviewed equipment")
    relative = f"recipe_drafts_zh_en.jsonl/{row['draft_id']}"
    existing = db.execute(
        "SELECT id,source_content_hash FROM recipe_variants WHERE source_path=?", (relative,)
    ).fetchone()
    if existing:
        if existing[1] != digest(raw)[:16]:
            raise ValueError("existing variant needs revision review")
        return existing[0]
    for code, entry in approval["new_ingredients"].items():
        if not db.execute("SELECT 1 FROM ingredients WHERE id=?", (code,)).fetchone():
            db.execute("INSERT INTO ingredients(id,parent_id,created_at) VALUES (?,?,?)",
                       (code, entry["parent"], entry["review_date"]))
            insert_name(db, "ingredient_names", "ingredient_id", code, entry["zh"], entry["en"],
                        [("nl", name, 0) for name in entry.get("nl", [])])
    dish = approval.get("existing_dish")
    if dish is None:
        dish = catalog_row["catalog_id"]
        db.execute("INSERT INTO dishes(id,cuisine_id) VALUES (?,?)", (dish, approval["cuisine"]))
        insert_name(db, "dish_names", "dish_id", dish, catalog_row["name_zh"], catalog_row["name_en"])
    source_name = "CookWhat V4 original home adaptations"
    source = db.execute("SELECT id FROM recipe_sources WHERE name=?", (source_name,)).fetchone()
    source_id = source[0] if source else db.execute(
        "INSERT INTO recipe_sources(name,license,attribution) VALUES (?,?,?)",
        (source_name, "CookWhat original editorial content", source_name),
    ).lastrowid
    row["source_revision"] = "v4d-cumulative"
    return publish(db, row, dish, source_id, relative, digest(raw)[:16],
                   [codes[item["ref"]] for item in row["ingredients"]],
                   equipment_ids=approval["equipment_ids"])


def optional_rows(path):
    return read_rows(path) if path.is_file() else []


def audit(db, root, checkpoint, approvals):
    catalog = {row["catalog_id"]: row for row in read_rows(root / "recipe_catalog.jsonl")}
    ingredients = {row["catalog_id"]: row for row in ingredient_candidates(
        db, read_rows(root / "ingredient_catalog.jsonl")
    )}
    tools = name_index(db, "equipment_names", "equipment_id")
    dishes = name_index(db, "dish_names", "dish_id")
    review = defaultdict(set)
    for name in ("ingredient_reference_review", "draft_ingredient_mapping_review"):
        for record in optional_rows(root / f"{name}.jsonl"):
            review[record["draft_id"]].add(name)
    similar = set()
    for record in optional_rows(root / "duplicate_variant_review.jsonl"):
        similar.update((record["catalog_id_a"], record["catalog_id_b"]))
    for record in optional_rows(root / "remaining_similarity_review.jsonl"):
        similar.update(item["id"] for item in record["records"])
    for record in optional_rows(root / "catalog_existing_db_name_matches.jsonl"):
        similar.add(record["catalog_id"])
    revised = {}
    held = set()
    if checkpoint:
        revised = {row["draft_id"]: row for row in read_rows(checkpoint / "green_bean_revised_staging.jsonl")}
        held = {row["draft_id"] for row in json.loads((checkpoint / "duplicate_egg_drafts_held.json").read_text())}
    existing = dict(db.execute("""
        SELECT source_recipe_id, id FROM recipe_variants
        WHERE source_id IN (SELECT id FROM recipe_sources WHERE name='CookWhat V3 Union editorial recipes')
          AND status='active'
    """))
    original_hashes = dict(db.execute("""
        SELECT source_recipe_id, source_content_hash FROM recipe_variants
        WHERE source_id IN (SELECT id FROM recipe_sources WHERE name='CookWhat V3 Union editorial recipes')
    """))
    reviewed_existing = {path: (identifier, content_hash) for path, identifier, content_hash in db.execute("""
        SELECT source_path, id, source_content_hash FROM recipe_variants
        WHERE source_id IN (SELECT id FROM recipe_sources WHERE name='CookWhat V4 original home adaptations')
    """)}
    ledger = []
    for line in (root / "recipe_drafts_zh_en.jsonl").read_bytes().splitlines():
        if not line.strip():
            continue
        row = json.loads(line)
        key = row["draft_id"]
        current = row
        if key in revised:
            # Apply the prior correction only where the two procedures still
            # refer to the same dish, quantities and original ingredient refs.
            fix = revised[key]
            if fix["name_zh"] == row["name_zh"] and all(
                [(i[field]) for i in fix["ingredients"]] == [(i[field]) for i in row["ingredients"]]
                for field in ("ref", "name_zh", "quantity", "unit")
            ):
                current = dict(row, steps=fix["steps"], estimated_total_min_range=fix["estimated_total_min_range"],
                               safety_references=fix["safety_references"])
        try:
            issues = draft_issues(current, catalog, ingredients, tools)
        except (KeyError, TypeError, ValueError, IndexError) as error:
            issues = {f"malformed_draft:{error}"}
        issues.update(review[key])
        matches = dishes.get(normalize(row["name_zh"]), set()) | dishes.get(normalize(row["name_en"]), set())
        if key in held or matches or similar.intersection(row.get("catalog_ids", [])):
            issues.add("dish_or_variant_similarity_review")
        risk = "elevated" if RISK.search(" ".join(i["name_zh"] + " " + i["name_en"] for i in row["ingredients"])) else "standard"
        record = {"draft_id": key, "name_zh": row["name_zh"], "source_content_hash": digest(line)[:16],
                  "catalog_ids": row.get("catalog_ids", []), "risk": risk, "checkpoint_revision_applied": current is not row}
        if key in existing:
            record.update(decision="existing_v3_retained", recipe_id=existing[key],
                          existing_content_hash=original_hashes[key])
        elif f"recipe_drafts_zh_en.jsonl/{key}" in reviewed_existing:
            recipe_id, existing_hash = reviewed_existing[f"recipe_drafts_zh_en.jsonl/{key}"]
            if existing_hash == record["source_content_hash"]:
                record.update(decision="already_present", recipe_id=recipe_id)
                issues.clear()
            else:
                record["decision"] = "quarantined"
                issues.add("existing_variant_revision_needs_review")
        elif key in approvals and "dish_or_variant_similarity_review" not in issues:
            db.execute("SAVEPOINT reviewed_draft")
            try:
                recipe = publish_reviewed(db, line, current, catalog[row["catalog_ids"][0]], approvals[key])
            except (ValueError, KeyError, TypeError, IndexError, sqlite3.IntegrityError) as error:
                db.execute("ROLLBACK TO reviewed_draft")
                issues.add(f"approval_failed:{error}")
                record["decision"] = "quarantined"
            else:
                record.update(decision="revised_and_added", recipe_id=recipe, original_flags=sorted(issues))
                issues.clear()
            finally:
                db.execute("RELEASE reviewed_draft")
        else:
            issues.add("semantic_review_required")
            record["decision"] = "quarantined"
        record["reasons"] = sorted(issues)
        ledger.append(record)
    if len({r["draft_id"] for r in ledger}) != len(ledger):
        raise ValueError("Duplicate draft IDs in cumulative input")
    return ledger, list(ingredient_candidates(db, read_rows(root / "ingredient_catalog.jsonl")))


def localization_audit(db):
    result = {}
    defects = []
    owners = dict(zip(NAME_TABLES, (
        "dishes", "recipe_variants", "ingredients", "cuisines", "equipment",
        "recipe_steps", "recipe_ingredients",
    ), strict=True))
    for table, owner in NAME_TABLES.items():
        localized = "AND is_primary=1" if table.endswith("_names") else ""
        ids = db.execute(f"SELECT id FROM {owners[table]} ORDER BY id").fetchall()
        paired = defaultdict(set)
        issues = Counter()
        fields = {
            "recipe_step_texts": ("instruction", "tips"),
            "recipe_ingredient_texts": ("quantity_text", "notes"),
        }.get(table, ("name",))
        for key, locale, *values in db.execute(f"""
            SELECT {owner}, locale, {", ".join(fields)} FROM {table}
            WHERE locale IN ('en','zh-CN') {localized} ORDER BY id
        """):
            paired[key].add(locale)
            for field, value in zip(fields, values):
                if not value:
                    continue
                han = re.search(r"[\u3400-\u9fff]", value)
                if locale == "en" and han:
                    issue = "han_in_english"
                elif locale == "zh-CN" and field in {"name", "instruction"} and not han:
                    issue = "chinese_label_or_step_without_han"
                else:
                    continue
                defects.append({"table": table, "owner_id": key, "locale": locale,
                                "field": field, "issue": issue, "text": value})
                issues[issue] += 1
        for key, in ids:
            for locale in sorted({"en", "zh-CN"} - paired[key]):
                defects.append({"table": table, "owner_id": key, "locale": locale,
                                "issue": "missing_locale"})
                issues["missing_locale"] += 1
        result[table] = {"owners": len(ids), "owners_with_both_locales": sum(
            len(paired[key]) == 2 for key, in ids
        ), "flags": issues}
    return result, defects


def write_jsonl(path, rows):
    staging = path.with_suffix(".tmp")
    with staging.open("w") as stream:
        for row in rows:
            print(json.dumps(row, ensure_ascii=False), file=stream)
    staging.replace(path)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for argument in ("production", "v3", "cumulative", "checkpoint", "output"):
        help_text = "Use '-' when importing onto a catalog that already includes V3." if argument == "v3" else (
            "Use '-' when there is no V4 working checkpoint." if argument == "checkpoint" else None
        )
        parser.add_argument(argument, type=Path, help=help_text)
    parser.add_argument("--approvals", type=Path)
    args = parser.parse_args()
    approvals = json.loads(args.approvals.read_text()) if args.approvals else {}
    verify_manifest(args.cumulative)
    v3 = args.v3 if args.v3 != Path("-") else None
    checkpoint = args.checkpoint if args.checkpoint != Path("-") else None
    checkpoint_db = None
    if checkpoint:
        if v3 is None:
            parser.error("The V4 checkpoint requires its matching V3 catalog")
        verify_manifest(checkpoint)
        checkpoint_db = checkpoint / "cookwhat-v4-working.sqlite"
        checkpoint_report = json.loads((checkpoint / "V4_WORKING_REPORT.json").read_text())
        if (file_digest(v3) != checkpoint_report["baseline_sha256"]
                or file_digest(checkpoint_db) != checkpoint_report["database_sha256"]):
            raise ValueError("The checkpoint is not based on the supplied V3 catalog")
    args.output.mkdir(parents=True, exist_ok=True)
    target = args.output / "cookwhat-v4-candidate.sqlite"
    for protected in (args.production, v3, checkpoint_db):
        if protected is not None and target.resolve() == protected.resolve():
            parser.error("Choose an independent output directory")
    scratch = args.output / "catalog-building.sqlite"
    # Exclusive create also avoids touching another run's scratch database.
    scratch.touch(exist_ok=False)
    try:
        with closing(readonly(args.production)) as src, closing(sqlite3.connect(scratch.resolve().as_uri(), uri=True)) as db:
            src.backup(db)
            db.execute("PRAGMA foreign_keys=ON")
            # SQLite URI support is enabled by the primary readonly connection.
            attach(db, "production", args.production)
            if v3:
                attach(db, "v3", v3)
            if checkpoint_db:
                attach(db, "repair", checkpoint_db)
            with db:
                if v3:
                    apply_existing_catalog(db)
                    assert_subset(db, "v3", CATALOG_TABLES)
                changes = apply_checkpoint(db) if checkpoint_db else {}
                assert_subset(db, "production", CATALOG_TABLES)
                ledger, ingredients = audit(db, args.cumulative, checkpoint, approvals)
                before = db.total_changes
                if checkpoint_db:
                    apply_checkpoint(db)
                replay, _ = audit(db, args.cumulative, checkpoint, approvals)
                if db.total_changes != before:
                    raise ValueError("Replayed draft or checkpoint wrote catalog rows")
                if [r.get("recipe_id") for r in ledger] != [r.get("recipe_id") for r in replay]:
                    raise ValueError("Replayed draft assigned a different stable ID")
                integrity = db.execute("PRAGMA main.integrity_check").fetchall()
                foreign_keys = db.execute("PRAGMA main.foreign_key_check").fetchall()
                if integrity != [("ok",)] or foreign_keys:
                    raise ValueError("Candidate failed SQLite validation")
                language_coverage, language_issues = localization_audit(db)
                report = {
                    "draft_decisions": Counter(row["decision"] for row in ledger),
                    "risk_counts": Counter(row["risk"] for row in ledger),
                    "ingredient_decisions": Counter(row["decision"] for row in ingredients),
                    "checkpoint_changes": changes,
                    "candidate_active": db.execute("SELECT COUNT(*) FROM recipe_variants WHERE status='active'").fetchone()[0],
                    "canonical_ingredients": db.execute("SELECT COUNT(*) FROM ingredients").fetchone()[0],
                    "integrity": "ok", "foreign_key_errors": 0, "production_rows_preserved": True,
                    "release_approved": False,
                    "idempotency_replay_writes": db.total_changes - before,
                    "bilingual_row_coverage": language_coverage,
                    "active_dishes": db.execute("SELECT COUNT(DISTINCT dish_id) FROM recipe_variants "
                                                "WHERE status='active'").fetchone()[0],
                }
        write_jsonl(args.output / "draft-decisions.jsonl", ledger)
        write_jsonl(args.output / "ingredient-decisions.jsonl", ingredients)
        write_jsonl(args.output / "localization-review.jsonl", language_issues)
        scratch.replace(target)
        report["candidate_sha256"] = file_digest(target)
        (args.output / "build-report.json").write_text(json.dumps(report, indent=2) + "\n")
        print(json.dumps(report, indent=2))
    finally:
        scratch.unlink(missing_ok=True)


if __name__ == "__main__":
    main()
