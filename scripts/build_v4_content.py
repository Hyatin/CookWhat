"""Audit remaining bilingual drafts and import hash-bound editorial decisions."""
import argparse
from collections import Counter, defaultdict
from contextlib import closing
from itertools import combinations
import json
from pathlib import Path
import re
import sqlite3

from build_v4_release import (
    assert_subset, bilingual, digest, file_digest, name_index, normalize,
    read_rows, readonly, valid_range, verify_manifest, write_jsonl,
)
from repair_v4_recipes import approve, repairs

ROOT = Path(__file__).resolve().parents[1]
TOOLS = {
    "knife": "knife", "cutting board": "chopping_board", "kitchen scale": "common",
    "food thermometer": "thermometer", "spatula": "common", "colander": "common",
    "frying pan": "frying_pan", "oven": "oven", "mixing bowl": "mixing_bowl",
    "saucepan or pot": "pot|saucepan", "wok": "wok", "spoon": "common",
    "heavy pot with lid": "lidded_pot", "refrigerator": "refrigerator", "pot": "pot",
    "soup pot": "pot", "pasta pot": "pot", "ladle": "common", "steamer": "steamer",
    "baking tray or tin": "baking_sheet|cake_tin", "baking tray": "baking_sheet",
    "heatproof plate": "common", "rolling pin": "rolling_pin", "baking tin": "cake_tin",
    "whisk": "whisk", "baking parchment": "common", "slotted spoon": "common",
    "immersion blender when blending is needed": "conditional:blender",
    "rolling pin for homemade dough": "conditional:rolling_pin",
    "heavy saucepan": "saucepan", "stock pot": "pot", "wooden spoon": "common",
    "baking tray or ovenproof dish": "baking_sheet|baking_dish", "lidded pot": "lidded_pot",
    "saucepan": "saucepan", "ovenproof dish": "baking_dish", "immersion blender": "blender",
    "blender": "blender", "baking tin or tray": "cake_tin|baking_sheet",
    "baking tray or loaf tin": "baking_sheet|loaf_tin", "heatproof tongs": "common",
    "deep heavy pot": "deep_pot", "oil thermometer": "oil_thermometer",
    "deep frying pan": "deep_frying_pan", "baking dish": "baking_dish",
    "grater": "grater", "cake tin": "cake_tin", "fine sieve": "common",
    "cooling rack": "cooling_rack", "tart tin": "tart_tin", "baking weights": "baking_weights",
    "steaming mold or basket": "steaming_mold|steamer", "mold": "review",
}
METHODS = {
    "pan": "pan_cooking", "pot": "pot_cooking", "wok": "wok_cooking", "oven": "oven_cooking",
    "braise": "braise", "soup": "soup", "pasta": "pasta", "cold": "cold_assembly",
    "bake": "bake", "steam": "steam", "steamer": "steam", "rice": "rice_cooking",
    "cake": "bake", "noodle": "noodle_cooking", "risotto": "risotto", "dough": "dough",
    "fry": "fry", "tart": "bake", "salad": "salad", "wok_stir_fry": "stir_fry",
    "vegetable_stir_fry": "stir_fry", "bread": "bread", "custard": "custard", "dumpling": "dumpling",
}
RISK = {
    "R01": re.compile(r"鸡(?!蛋)|鸭(?!蛋)|鹅|鹌鹑(?!蛋)|火鸡|poultry|\bchicken\b(?! eggs?)|\bduck\b(?! eggs?)|turkey", re.I),
    "R02": re.compile(r"肉(?!豆蔻)|猪|牛(?!奶|油|油果)|羊(?!奶|肚菌)|火腿|肝|肚|肠|pork|beef|lamb|veal", re.I),
    "R03": re.compile(r"鱼|虾|蟹|贝|蚝|蛤|海蜇|鱿|鱔|鳝|章鱼|蛏|shrimp|fish|oyster|scallop", re.I),
    "R04": re.compile(r"鸡蛋|鸭蛋|蛋黄|蛋清|\beggs?\b|mayo", re.I),
    "R05": re.compile(r"四季豆|豆角|豆芽|扁豆|芸豆|腰豆|豇豆|竹笋|百合|银耳|木耳|green beans|kidney beans", re.I),
    "R06": re.compile(r"熟.*米饭|熟米|熟饭|隔夜饭|cooked rice", re.I),
}
TEMPLATE = re.compile(r"按下述收尾要求调整先后顺序|发糕不排气，仅检查面糊膨胀|following the finishing sequence below")
RULES = {
    "Q01": "Ingredient ID or form remains ambiguous",
    "Q02": "Listed ingredient absent from structured step references",
    "Q03": "Step references a non-existent ingredient",
    "Q04": "Chinese/English numbers still differ after equivalent-expression review",
    "Q05": "Known defective or extraneous template instruction",
    "Q06": "Quantity, unit, step sequence, language, or range validation failed",
    "Q07": "Ingredient references appear copied wholesale to every step",
    "Q08": "No ingredient carries a core role",
    "P01": "Editorial recipe acceptance outstanding",
    "P02": "Possible duplicate or variant requires dish-level decision",
    "P03": "Equipment label unresolved, conditional, or has alternatives",
    "P04": "Food safety review required for flagged class",
    "P05": "No automated food defect found; sensory and completeness review remains",
}
FOOD_DEFECTS = {f"Q{i:02}" for i in range(1, 9)}

REFERENCE_TERMS = []
for line in (ROOT / "data/mappings/v4-step-reference-terms.tsv").read_text().splitlines():
    if line and not line.startswith("#"):
        ingredient, zh, en = line.split("\t")
        REFERENCE_TERMS.append((ingredient, re.compile(zh), re.compile(en, re.I)))


def stage_reference_gaps(row, resolved):
    used = {ref for step in row["steps"] for ref in step["ingredient_refs"]}
    candidates = []
    for label, zh, en in REFERENCE_TERMS:
        named = [item for item in row["ingredients"] if re.search(label, item["name_zh"])]
        if len(named) != 1:
            continue
        ingredient = named[0]
        ref = ingredient["ref"]
        if ref in used or ref not in resolved:
            continue
        # Generic vocabulary can evidence one listed ingredient only. Reject
        # candidates that also match the name of a different listed ingredient.
        peers = [item for item in row["ingredients"] if item["ref"] != ref]
        if any(zh.search(item["name_zh"]) or en.search(item["name_en"]) for item in peers):
            continue
        for step in row["steps"]:
            if zh.search(step["text_zh"]) and en.search(step["text_en"]):
                step["ingredient_refs"].append(ref)
                used.add(ref)
                candidates.append({"step": step["order"], "ref": ref, "kind": "bilingual_operation_terms"})
                break
    return sorted(item["ref"] for item in row["ingredients"] if item["ref"] not in used), candidates


def tool_records(draft, lookup):
    records = []
    for item in draft["equipment"]:
        zh, en = item["name_zh"], item["name_en"]
        both = lookup.get(normalize(zh), set()) & lookup.get(normalize(en), set())
        code = TOOLS.get(en.casefold())
        if en.casefold() == "frying pan" and zh == "炒锅":
            code = "review"
        if not code and len(both) == 1:
            code = next(iter(both))
        records.append({"zh": zh, "en": en, "mapping": code or "review"})
    return records


def classify(row, prior, tools, missing, unmapped, numbers):
    findings = defaultdict(list)
    refs = {item["ref"] for item in row["ingredients"]}
    if not any(item["role"] == "CORE" for item in row["ingredients"]):
        findings["Q08"].append("core roles absent")
    if unmapped:
        findings["Q01"] = unmapped
    if missing:
        findings["Q02"] = missing
    for order, step in enumerate(row["steps"], 1):
        extra = sorted(set(step["ingredient_refs"]) - refs)
        if extra:
            findings["Q03"].append({"step": order, "refs": extra})
        if TEMPLATE.search(step["text_zh"] + " " + step["text_en"]):
            findings["Q05"].append(order)
        if step["order"] != order or not bilingual(step["text_zh"], step["text_en"]) or not valid_range(
            step["duration_min_range"]
        ):
            findings["Q06"].append(f"step:{order}")
    for item in row["ingredients"]:
        if not (isinstance(item["quantity"], (int, float)) and 0 < item["quantity"] < float("inf")) or item["unit"] not in {
            "g", "mL", "piece", "slice", "sheet"
        }:
            findings["Q06"].append(item["ref"])
    if not valid_range(row["estimated_total_min_range"]):
        findings["Q06"].append("total duration")
    if len(refs) >= 5 and len(row["steps"]) >= 3 and all(set(s["ingredient_refs"]) == refs for s in row["steps"]):
        findings["Q07"].append("all ingredients listed on every step")
    disagreements = [n for n in numbers if n["decision"] == "needs_semantic_comparison"]
    if disagreements:
        findings["Q04"] = disagreements
    findings["P01"].append("no signed recipe decision")
    if "dish_or_variant_similarity_review" in prior["previous_flags"]:
        findings["P02"].append(row["catalog_ids"][0])
    unresolved_tools = [t for t in tools if t["mapping"] == "review" or "|" in t["mapping"]
                        or t["mapping"].startswith("conditional:")]
    if unresolved_tools:
        findings["P03"] = unresolved_tools
    ingredients = " ".join(i["name_zh"] + " " + i["name_en"] for i in row["ingredients"])
    risk = sorted(rule for rule, pattern in RISK.items() if pattern.search(ingredients))
    if risk:
        findings["P04"] = risk
    if not FOOD_DEFECTS.intersection(findings):
        findings["P05"].append("automated checks clear")
    return dict(findings), risk


def build(db, original, account, prior, before_path, output, editorial):
    maps = read_rows(account / "catalog-mapping.jsonl")
    mapping = {r["catalog_id"]: r["canonical_id"] for r in maps if r["canonical_id"]}
    overrides = {(r["draft_id"], r["ref"]): r["canonical_id"] for r in read_rows(account / "reference-overrides.jsonl")}
    pairs = defaultdict(lambda: (set(), set()))
    pairs["catalog"] = {r["catalog_id"]: (r["zh"], r["en"]) for r in maps}
    for key, locale, value in db.execute("SELECT ingredient_id,locale,name FROM ingredient_names"):
        if locale in {"zh-CN", "en"}:
            pairs[key][locale == "en"].add(value.casefold().strip())
    scoped_path = ROOT / "data/mappings/v4-content-reference-overrides.json"
    scoped = json.loads(scoped_path.read_text()) if scoped_path.is_file() else {}
    catalog = {r["catalog_id"]: r for r in read_rows(original / "recipe_catalog.jsonl")}
    numeric = json.loads((ROOT / "data/i18n/v4-numeric-repairs.json").read_text())
    revised = {}
    checkpoint = original.parent / "checkpoint" / "green_bean_revised_staging.jsonl"
    if checkpoint.is_file():
        revised = {r["draft_id"]: r for r in read_rows(checkpoint)}
    names = name_index(db, "dish_names", "dish_id")
    tools = name_index(db, "equipment_names", "equipment_id")
    ledger, errors, remaining, before = [], [], [], []
    dish_targets = {row["draft_id"]: row["recipe_id"] for row in prior.values()
                    if row.get("recipe_id") and row["decision"] != "quarantined"}
    pending_merges = []
    for raw in (original / "recipe_drafts_zh_en.jsonl").read_bytes().splitlines():
        draft = json.loads(raw)
        key = draft["draft_id"]
        old = prior[key]
        if old["decision"] != "quarantined":
            ledger.append(old)
            continue
        if key in revised:
            fix = revised[key]
            if fix["ingredients"] == draft["ingredients"]:
                draft = dict(draft, steps=fix["steps"], estimated_total_min_range=fix["estimated_total_min_range"],
                             safety_references=fix["safety_references"])
        approval = editorial.get(key, {})
        source_hash = digest(raw)
        numeric_review = numeric.get(key, {})
        for review in (approval, numeric_review):
            if review and review["source_sha256"] != source_hash:
                raise ValueError(f"Stale editorial review: {key}")
        edit = dict(approval, edits={**numeric_review.get("edits", {}), **approval.get("edits", {})})
        clean, resolved, unmapped, _, missing, _, numbers = repairs(draft, mapping, overrides, pairs, edit)
        tools_used = tool_records(draft, tools)
        if approval or key in scoped:
            original_repair = repairs(draft, mapping, overrides, pairs, numeric_review)
            findings, risk = classify(original_repair[0], old, tools_used, original_repair[4],
                                      original_repair[2], original_repair[6])
        else:
            findings, risk = classify(clean, old, tools_used, missing, unmapped, numbers)
        for override in scoped.get(key, []):
            ref = override["ref"]
            original_item = next(i for i in draft["ingredients"] if i["ref"] == ref)
            if (override["source_sha256"] != source_hash
                or original_item["name_zh"] != override["name_zh"] or original_item["name_en"] != override["name_en"]
                or override["canonical_id"] not in pairs):
                raise ValueError(f"Stale ingredient reference override: {key}/{ref}")
            resolved[ref] = override["canonical_id"]
            unmapped = [item for item in unmapped if item["ref"] != ref]
        audit = {"draft_id": key, "name_zh": draft["name_zh"], "source_sha256": source_hash,
                 "method_id": METHODS.get(draft["method"], "review"), "equipment": tools_used,
                 "risk": risk, "rules": findings,
                 "content_defect_detected": bool(FOOD_DEFECTS.intersection(findings))}
        before.append(audit)
        result = dict(audit, decision="quarantined")
        if not approval:
            missing, staging_edits = stage_reference_gaps(clean, resolved)
            findings, risk = classify(clean, old, tools_used, missing, unmapped, numbers)
            result.update(rules=findings, content_defect_detected=bool(FOOD_DEFECTS.intersection(findings)),
                          staged_reference_edits=staging_edits)
        if approval.get("duplicate_of") or approval.get("merge_into_recipe_id"):
            pending_merges.append((result, approval, clean, resolved))
            ledger.append(result)
            continue
        if approval:
            db.execute("SAVEPOINT content_record")
            try:
                entry = catalog[draft["catalog_ids"][0]]
                titles = (entry["name_zh"], approval.get("title_en", entry["name_en"]))
                variant_of = approval.get("variant_of") or approval.get("legacy_recipe_id")
                if variant_of:
                    parent_id = approval.get("legacy_recipe_id") or dish_targets[variant_of]
                    dish, = db.execute("SELECT dish_id FROM recipe_variants WHERE id=?", (parent_id,)).fetchone()
                    approval = dict(approval, existing_dish=dish)
                elif any(names.get(normalize(title)) for title in titles):
                    raise ValueError("collides with existing dish title")
                for item in clean["ingredients"]:
                    if item["ref"] in approval["core"]:
                        item["role"] = "CORE"
                after_findings, _ = classify(clean, old, tools_used, missing, unmapped, numbers)
                blockers = sorted(FOOD_DEFECTS.intersection(after_findings))
                if blockers:
                    raise ValueError(f"unresolved food rules: {', '.join(blockers)}")
                if risk and not approval.get("safety_review"):
                    raise ValueError("elevated recipe needs explicit safety review")
                if "P02" in findings and not (variant_of or approval.get("similarity_note")):
                    raise ValueError("existing review requires a dish identity decision")
                recipe_id = approve(db, raw, clean, resolved, entry, approval)
                result.update(decision="independent_variant" if variant_of else "revised_and_added", recipe_id=recipe_id)
                dish_targets[key] = recipe_id
                if not variant_of:
                    for title in titles:
                        names[normalize(title)].add(entry["catalog_id"])
            except (ValueError, KeyError, sqlite3.IntegrityError) as error:
                db.execute("ROLLBACK TO content_record")
                result["publish_error"] = str(error)
            finally:
                db.execute("RELEASE content_record")
        if result["decision"] == "quarantined":
            errors.append(result)
            clean["repair_context"] = {"original_sha256": source_hash, "mapped_ingredients": resolved,
                                       "method_id": audit["method_id"], "equipment": tools_used,
                                       "rule_ids": sorted(result["rules"]), "staged_reference_edits": result.get("staged_reference_edits", [])}
            remaining.append(clean)
        ledger.append(result)
    for result, approval, clean, resolved in pending_merges:
        target = approval.get("merge_into_recipe_id") or dish_targets.get(approval.get("duplicate_of"))
        if target and approval.get("reason") and db.execute(
            "SELECT 1 FROM recipe_variants WHERE id=? AND status='active'", (target,)
        ).fetchone():
            db.execute("INSERT INTO recipe_draft_merge VALUES (?,?,?,?)",
                       (result["draft_id"], result["source_sha256"], target, approval["reason"]))
            result.update(decision="merged_duplicate", recipe_id=target, reason=approval["reason"])
        else:
            result["publish_error"] = "reviewed merge target not available"
            errors.append(result)
            clean["repair_context"] = {"original_sha256": result["source_sha256"],
                                       "mapped_ingredients": resolved, "method_id": result["method_id"],
                                       "equipment": result["equipment"], "rule_ids": sorted(result["rules"])}
            remaining.append(clean)
    if len(ledger) != len(prior):
        raise ValueError("Draft input or prior ledger completeness mismatch")
    write_jsonl(before_path, before)
    write_jsonl(output / "remaining-recipe-drafts-zh-en.jsonl", remaining)
    write_jsonl(output / "remaining-error-ledger.jsonl", errors)
    write_jsonl(output / "content-ledger.jsonl", ledger)
    return before, errors, ledger


def summary(rows):
    exact = Counter(" ".join(sorted(row["rules"])) for row in rows)
    pairwise = Counter(" ".join(pair) for row in rows for pair in combinations(sorted(row["rules"]), 2))
    return {
        "recipes": len(rows),
        "by_rule": Counter(rule for row in rows for rule in row["rules"]),
        "exact_reason_intersections": dict(exact.most_common()),
        "pairwise_intersections": dict(pairwise.most_common()),
        "specific_defect_or_mapping_issue": sum(row["content_defect_detected"] for row in rows),
        "no_confirmed_defect": sum(not row["content_defect_detected"] for row in rows),
        "low_risk_no_detected_defect_no_similarity": sum(
            not row["risk"] and not row["content_defect_detected"] and "P02" not in row["rules"] for row in rows
        ),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("package", "previous", "output"):
        parser.add_argument(name, type=Path)
    parser.add_argument("--reviews", type=Path)
    args = parser.parse_args()
    verify_manifest(args.package)
    args.output.mkdir(parents=True, exist_ok=True)
    prior = {r["draft_id"]: r for r in read_rows(args.previous / "repair-ledger.jsonl")}
    editorial = json.loads(args.reviews.read_text()) if args.reviews else {}
    baseline = args.previous / "cookwhat-v4-repaired.sqlite"
    target = args.output / "cookwhat-v4-content.sqlite"
    scratch = args.output / "content-building.sqlite"
    scratch.touch(exist_ok=False)
    try:
        with closing(readonly(baseline)) as source, closing(sqlite3.connect(scratch.resolve().as_uri(), uri=True)) as db:
            source.backup(db)
            db.execute("PRAGMA foreign_keys=ON")
            db.execute("ATTACH DATABASE ? AS baseline", (baseline.resolve().as_uri() + "?mode=ro",))
            with db:
                before, after, ledger = build(db, args.package, args.previous, prior,
                                              args.output / "initial-error-ledger.jsonl", args.output, editorial)
                assert_subset(db, "baseline", ("ingredients", "ingredient_names", "dishes", "recipe_variants",
                                                "recipe_steps", "recipe_ingredients", "recipe_equipment"))
                if db.execute("PRAGMA main.integrity_check").fetchall() != [("ok",)] or db.execute(
                    "PRAGMA main.foreign_key_check"
                ).fetchone():
                    raise ValueError("Candidate SQLite validation failed")
                report = {
                    "rules": RULES, "risk_classes": dict(zip(RISK, ("poultry", "meat", "seafood", "egg",
                                                                   "risk-sensitive plant", "cooked rice"), strict=True)),
                    "before": summary(before), "remaining": summary(after),
                    "active_recipes": db.execute("SELECT count(*) FROM recipe_variants WHERE status='active'").fetchone()[0],
                    "active_dishes": db.execute("SELECT count(DISTINCT dish_id) FROM recipe_variants WHERE status='active'").fetchone()[0],
                    "ingredient_count": db.execute("SELECT count(*) FROM ingredients").fetchone()[0],
                    "admitted": [r["recipe_id"] for r in ledger if r.get("rules") and r["decision"] in {"revised_and_added", "independent_variant"}],
                    "catalog_gate": {"sqlite_integrity_ok": True, "foreign_key_errors": 0,
                                     "previous_active_rows_preserved": True,
                                     "hold_scope": "individual unaccepted drafts"},
                    "new_content_decisions": Counter(r["decision"] for r in ledger if r.get("rules")),
                    "production_released": False,
                }
        report["candidate_sha256"] = file_digest(scratch)
        report["baseline_sha256"] = file_digest(baseline)
        scratch.replace(target)
        (args.output / "content-report.json").write_text(json.dumps(report, indent=2) + "\n")
        write_jsonl(args.output / "equipment-and-method-mapping.jsonl",
                    [{"draft_id": r["draft_id"], "method_id": r["method_id"], "equipment": r["equipment"]} for r in before])
        print(json.dumps({k: v for k, v in report.items() if k not in {"rules", "risk_classes"}}, indent=2))
    finally:
        scratch.unlink(missing_ok=True)


if __name__ == "__main__":
    main()
