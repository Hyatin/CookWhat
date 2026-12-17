"""Verify the V4 repair export, stage deltas, and append locally reviewed recipes."""
import argparse
from collections import Counter, defaultdict
from contextlib import closing
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import sqlite3
from zipfile import ZipFile

from build_v4_content import FOOD_DEFECTS, classify
from build_v4_release import (
    CATALOG_TABLES, NUMBERS, assert_subset, digest, file_digest, name_index, normalize,
    read_rows, readonly, verify_manifest, write_jsonl,
)
from repair_v4_recipes import approve, measurement_signature, number_words

FIELDS = {"steps", "ingredients", "notes_zh", "notes_en", "safety_references"}
ALLOWED_FORMS = {"fine_cornmeal", "coconut_milk", "white_wine_vinegar", "quark", "rice_vinegar"}


def indexed(rows, key):
    result = {row[key]: row for row in rows}
    if len(result) != len(rows):
        raise ValueError(f"Duplicate {key}")
    return result


def verified_snapshot(previous, patch):
    info = json.loads((patch / "input-source.json").read_text())
    bundle = previous / info["input_zip"]
    if file_digest(bundle) != info["input_zip_sha256"]:
        raise ValueError("Repair bundle SHA-256 mismatch")
    with ZipFile(bundle) as archive:
        manifest = (patch / "INPUT_SHA256SUMS").read_bytes()
        if archive.read("SHA256SUMS") != manifest:
            raise ValueError("Repair bundle manifest mismatch")
        for record in manifest.decode().splitlines():
            checksum, name = record.split(maxsplit=1)
            if hashlib.sha256(archive.read(name)).hexdigest() != checksum:
                raise ValueError(f"Repair bundle member differs: {name}")
        for name in ("remaining-recipe-drafts-zh-en.jsonl", "remaining-error-ledger.jsonl", "cookwhat-v4-content.sqlite"):
            if digest(archive.read(name)) != file_digest(previous / name):
                raise ValueError(f"Workspace diverges from repair input: {name}")
    base = indexed(read_rows(previous / "remaining-recipe-drafts-zh-en.jsonl"), "draft_id")
    if len(base) != info["drafts"]:
        raise ValueError("Repair source draft count differs")
    return base


def group_by_draft(path, snapshot):
    result = defaultdict(list)
    for record in read_rows(path):
        source = snapshot[record["draft_id"]]["repair_context"]["original_sha256"]
        if record["original_sha256"] != source:
            raise ValueError(f"Source hash differs: {record['draft_id']}")
        result[record["draft_id"]].append(record)
    return result


def apply_delta(base, patch, inspection):
    fields = patch.get("revised_fields", {})
    if fields.keys() - FIELDS:
        raise ValueError("Patch contains an unsupported field")
    row = deepcopy(base)
    row.update(deepcopy(fields))
    if {k: v for k, v in row.items() if k != "repair_context"} != {k: v for k, v in inspection.items() if k != "repair_context"}:
        raise ValueError(f"Patch does not reproduce inspection snapshot: {base['draft_id']}")
    for original, revised in zip(base["ingredients"], row["ingredients"], strict=True):
        if any(original[key] != revised[key] for key in ("ref", "quantity", "unit", "ingredient_catalog_id")):
            raise ValueError("Patch changed ingredient identity or amounts")
    for original, revised in zip(base["steps"], row["steps"], strict=True):
        if any(original[key] != revised[key] for key in ("order", "phase", "duration_min_range")):
            raise ValueError("Patch changed the operation order or estimated range")
    return row


def build(db, cumulative, previous, patch, output, reviews, base):
    deltas = {key: items[0] for key, items in group_by_draft(patch / "recipe-patches.jsonl", base).items()
              if len(items) == 1}
    if len(deltas) != len(read_rows(patch / "recipe-patches.jsonl")):
        raise ValueError("Duplicate patch draft ID")
    equipment = group_by_draft(patch / "equipment-resolutions.jsonl", base)
    proposed_forms = group_by_draft(patch / "ingredient-resolution-overrides.jsonl", base)
    proposed_reviews = group_by_draft(patch / "editorial-recommendations.jsonl", base)
    inspection = indexed(read_rows(patch / "revised-drafts-zh-en.jsonl"), "draft_id")
    old_errors = indexed(read_rows(previous / "remaining-error-ledger.jsonl"), "draft_id")
    catalog = indexed(read_rows(cumulative / "recipe_catalog.jsonl"), "catalog_id")
    originals = {json.loads(raw)["draft_id"]: raw for raw in
                 (cumulative / "recipe_drafts_zh_en.jsonl").read_bytes().splitlines()}
    if not base.keys() == inspection.keys() == old_errors.keys() or reviews.keys() - base.keys():
        raise ValueError("Draft sets differ")
    ingredients = {row[0] for row in db.execute("SELECT id FROM ingredients")}
    equipment_ids = {row[0] for row in db.execute("SELECT id FROM equipment")}
    names = name_index(db, "dish_names", "dish_id")
    ledger, remaining, merges = [], [], []
    admitted = {}
    for key, base_row in base.items():
        raw = originals[key]
        source_hash = base_row["repair_context"]["original_sha256"]
        if digest(raw) != source_hash:
            raise ValueError(f"Cumulative raw mismatch: {key}")
        delta = deltas.get(key, {})
        row = apply_delta(base_row, delta, inspection[key])
        context = row["repair_context"]
        resolved = dict(context["mapped_ingredients"])
        forms = []
        for form in proposed_forms[key]:
            code = form["canonical_id"]
            item = next(i for i in row["ingredients"] if i["ref"] == form["ref"])
            keep = (code in ALLOWED_FORMS and code in ingredients and item["name_zh"] == form["name_zh"]
                    and item["name_en"] == form["name_en"])
            if keep:
                resolved[item["ref"]] = code
            forms.append(dict(form, accepted_local_mapping=keep))
        tools = deepcopy(context["equipment"])
        for proposal in equipment[key]:
            ids = proposal["selected_equipment_ids"]
            if len(ids) != 1 or ids[0] not in equipment_ids or proposal["role"] != "REQUIRED":
                continue
            for tool in tools:
                if (tool["zh"], tool["en"], tool["mapping"]) == (
                    proposal["original_zh"], proposal["original_en"], proposal["original_mapping"]
                ):
                    tool["mapping"] = ids[0]
                    tool["status"] = "proposal_uses_existing_id"
        review = reviews.get(key)
        if review:
            if review["original_sha256"] != source_hash or review["revised_sha256"] != digest(
                json.dumps(row, sort_keys=True, ensure_ascii=False).encode()
            ):
                raise ValueError(f"Local review no longer matches staged revision: {key}")
            row = deepcopy(row)
            for item in row["ingredients"]:
                if item["ref"] in review["core"]:
                    item["role"] = "CORE"
            for step in row["steps"]:
                if str(step["order"]) in review.get("edits", {}):
                    step["text_zh"], step["text_en"] = review["edits"][str(step["order"])]
        refs = {item["ref"] for item in row["ingredients"]}
        missing = sorted(refs - {r for s in row["steps"] for r in s["ingredient_refs"]})
        unmapped = [{"ref": i["ref"], "zh": i["name_zh"], "en": i["name_en"]}
                    for i in row["ingredients"] if resolved.get(i["ref"]) not in ingredients]
        numbers, equivalent = [], []
        for step in row["steps"]:
            zh, en = step["text_zh"], step["text_en"]
            if Counter(NUMBERS.findall(zh)) != Counter(NUMBERS.findall(en)):
                if measurement_signature(number_words(zh, "zh-CN")) == measurement_signature(number_words(en, "en")):
                    equivalent.append(step["order"])
                else:
                    numbers.append({"step": step["order"], "zh": zh, "en": en,
                                    "decision": "needs_semantic_comparison"})
        flags = ["dish_or_variant_similarity_review"] if "P02" in old_errors[key]["rules"] else []
        findings, risk = classify(row, {"previous_flags": flags}, tools, missing, unmapped, numbers)
        record = {"draft_id": key, "original_sha256": source_hash, "name_zh": row["name_zh"],
                  "rules": findings, "risk": risk, "patched": bool(delta),
                  "changes": dict(Counter(c["kind"] for c in delta.get("changes", []))),
                  "editorial_recommended": bool(proposed_reviews[key]), "ingredient_forms": forms,
                  "equipment_mapping": tools, "decision": "quarantined"}
        ledger.append(record)
        if review and review.get("duplicate_of"):
            merges.append((record, row, review))
            continue
        if review:
            db.execute("SAVEPOINT admit_patch")
            try:
                entry = catalog[row["catalog_ids"][0]]
                blocked = sorted(FOOD_DEFECTS.intersection(findings))
                if blocked or risk and not review.get("safety_review"):
                    raise ValueError(f"Outstanding rules: {blocked or risk}")
                titles = (entry["name_zh"], review.get("title_en", entry["name_en"]))
                relative = f"recipe_drafts_zh_en.jsonl/{key}"
                existing = db.execute("SELECT id,source_content_hash FROM recipe_variants WHERE source_path=?",
                                      (relative,)).fetchone()
                if existing:
                    if existing[1] != source_hash[:16]:
                        raise ValueError("Stored source version differs")
                    record.update(decision="already_present", recipe_id=existing[0])
                else:
                    if any(names.get(normalize(title)) for title in titles):
                        raise ValueError("Existing dish title requires an explicit variant decision")
                    if flags and not review.get("similarity_note"):
                        raise ValueError("Unresolved dish comparison")
                    recipe = approve(db, raw, row, resolved, entry, dict(
                        review, source_sha256=source_hash, equivalent_number_steps=equivalent, keep_notes=True
                    ))
                    record.update(decision="admitted", recipe_id=recipe)
                    for title in titles:
                        names[normalize(title)].add(entry["catalog_id"])
            except (ValueError, KeyError, sqlite3.IntegrityError) as error:
                db.execute("ROLLBACK TO admit_patch")
                record["publish_error"] = str(error)
            finally:
                db.execute("RELEASE admit_patch")
        if record.get("recipe_id"):
            admitted[key] = record["recipe_id"]
        if record["decision"] == "quarantined":
            row["repair_context"].update(mapped_ingredients=resolved, rule_ids=sorted(findings), equipment=tools)
            remaining.append(row)
    for record, row, review in merges:
        target = admitted.get(review["duplicate_of"])
        if target:
            db.execute("INSERT OR IGNORE INTO recipe_draft_merge VALUES (?,?,?,?)",
                       (record["draft_id"], record["original_sha256"], target, review["reason"]))
            record.update(decision="merged_duplicate", recipe_id=target, reason=review["reason"])
        else:
            record["publish_error"] = "Reviewed duplicate target did not pass"
            remaining.append(row)
    write_jsonl(output / "patch-ledger.jsonl", ledger)
    write_jsonl(output / "remaining-recipe-drafts-zh-en.jsonl", remaining)
    write_jsonl(output / "remaining-error-ledger.jsonl", [row for row in ledger if row["decision"] == "quarantined"])
    return ledger


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("cumulative", "previous", "patch", "output"):
        parser.add_argument(key, type=Path)
    parser.add_argument("--reviews", type=Path)
    args = parser.parse_args()
    verify_manifest(args.patch)
    verify_manifest(args.cumulative)
    base = verified_snapshot(args.previous, args.patch)
    reviews = json.loads(args.reviews.read_text()) if args.reviews else {}
    args.output.mkdir(parents=True, exist_ok=True)
    source = args.previous / "cookwhat-v4-content.sqlite"
    target = args.output / "cookwhat-v4-patched.sqlite"
    scratch = args.output / "patch-building.sqlite"
    scratch.touch(exist_ok=False)
    try:
        with closing(readonly(source)) as parent, closing(sqlite3.connect(scratch.resolve().as_uri(), uri=True)) as db:
            parent.backup(db)
            db.execute("PRAGMA foreign_keys=ON")
            db.execute("ATTACH DATABASE ? AS baseline", (source.resolve().as_uri() + "?mode=ro",))
            with db:
                ledger = build(db, args.cumulative, args.previous, args.patch, args.output, reviews, base)
                assert_subset(db, "baseline", CATALOG_TABLES)
                if db.execute("PRAGMA main.integrity_check").fetchall() != [("ok",)] or db.execute(
                    "PRAGMA main.foreign_key_check"
                ).fetchone():
                    raise ValueError("Catalog failed integrity checks")
                report = {
                    "draft_decisions": Counter(row["decision"] for row in ledger),
                    "patch_records_verified": sum(row["patched"] for row in ledger),
                    "proposed_changes": dict(sum((Counter(row["changes"]) for row in ledger), Counter())),
                    "remaining_rules": Counter(rule for row in ledger if row["decision"] == "quarantined" for rule in row["rules"]),
                    "accepted_ingredient_forms": sum(f["accepted_local_mapping"] for row in ledger for f in row["ingredient_forms"]),
                    "active_recipes": db.execute("SELECT count(*) FROM recipe_variants WHERE status='active'").fetchone()[0],
                    "active_dishes": db.execute("SELECT count(DISTINCT dish_id) FROM recipe_variants WHERE status='active'").fetchone()[0],
                    "ingredients": db.execute("SELECT count(*) FROM ingredients").fetchone()[0],
                    "integrity": "ok", "foreign_key_errors": 0, "previous_rows_preserved": True,
                }
        report["candidate_sha256"] = file_digest(scratch)
        scratch.replace(target)
        (args.output / "patch-report.json").write_text(json.dumps(report, indent=2) + "\n")
        print(json.dumps(report, indent=2))
    finally:
        scratch.unlink(missing_ok=True)


if __name__ == "__main__":
    main()
