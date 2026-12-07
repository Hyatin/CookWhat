"""Generate recipe-role and food identity evidence without converting unknowns to safety claims."""
import argparse
from collections import Counter, defaultdict
from contextlib import closing
import json
from pathlib import Path
import re
import sqlite3

from backend.app.recommendation.relevance import PANTRY, SEASONING_IDS

ANNEX_II = "https://eur-lex.europa.eu/eli/reg/2011/1169/oj/eng"
# Positive, intrinsic label evidence only. Compound products still require the actual label.
LABEL_GROUPS = {
    "milk": r"milk|cheese|butter|yogurt|yoghurt|cheddar|parmesan|paneer|mozzarella",
    "egg": r"eggs?",
    "soy": r"soybeans?|soy bean|tofu|edamame",
    "wheat": r"wheat|spelt|durum",
    "sesame": r"sesame",
    "peanut": r"peanuts?",
    "tree_nuts": r"almonds?|walnuts?|hazelnuts?|cashews?|pistachios?|pecans?",
    "fish": r"salmon|cod|tuna|trout|anchov(?:y|ies)|mackerel|sardines?",
    "crustaceans": r"shrimp|prawns?|crabs?|lobsters?",
    "molluscs": r"clams?|oysters?|mussels?|squid|scallops?|octopus",
    "celery": r"celery|celeriac",
    "mustard": r"mustard",
    "lupin": r"lupin|lupine",
}
NEGATED = re.compile(r"\b(?:free|vegan|plant.based|imitation|substitute|flavou?red|style)\b", re.I)
COMPOUND = re.compile(r"\b(?:soups?|sauces?|past[eas]|stock|broth|bouillon|paste|spice mix|blend|"
                      r"seasoning|dressings?|sausages?|breads?|noodles?|wrappers?|dumplings?|"
                      r"curry powder|pastr(?:y|ies)|mayonnaise|extract|concentrate)\b", re.I)
PROCESSING = re.compile(r"\b(?:frozen|canned|dried|smoked|pickled|cured|fermented|cooked|raw|ground|powder(?:ed)?)\b", re.I)
NON_DAIRY = re.compile(r"\b(?:coconut|oat|soy|almond|rice|peanut|cashew|cocoa)\s+(?:milk|cream|butter)\b", re.I)


def exact_terms(text, names, language):
    for name in names:
        if language == "en" and len(name) >= 4 and re.search(r"(?<!\w)" + re.escape(name) + r"(?!\w)", text, re.I):
            yield name
        if language == "zh-CN" and len(name) >= 2 and name in text:
            yield name


def load(path):
    with path.open() as stream:
        return list(map(json.loads, stream))


def dump(path, rows):
    with path.open("w") as stream:
        for row in rows:
            stream.write(json.dumps(row, ensure_ascii=False) + "\n")


def audit(args):
    foods = {r["id"]: r for r in load(args.inventory / "ingredients.jsonl")}
    recipes = load(args.inventory / "recipes.jsonl")
    draft_index = {}
    if args.drafts:
        for r in load(args.drafts):
            for key in [r.get("draft_id"), *r.get("catalog_ids", [])]:
                if key:
                    draft_index[key] = r
    with closing(sqlite3.connect(args.database.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        steps = defaultdict(lambda: defaultdict(list))
        for rid, lang, instruction in db.execute(
            "SELECT s.recipe_id,t.locale,t.instruction FROM recipe_steps s JOIN recipe_step_texts t ON t.step_id=s.id "
            "JOIN recipe_variants v ON v.id=s.recipe_id WHERE v.status='active' ORDER BY s.recipe_id,s.step_number"
        ):
            steps[rid][lang].append(instruction or "")
    allergen_ledger = {}
    for key, food in foods.items():
        name = food["names"]["en"][0] if food["names"].get("en") else ""
        compound = bool(COMPOUND.search(name))
        positive = [group for group, expression in LABEL_GROUPS.items()
                    if not NEGATED.search(name) and re.search(r"\b(?:" + expression + r")\b", name, re.I)
                    and (group != "milk" or not NON_DAIRY.search(name))]
        allergen_ledger[key] = {"id": key, "names": food["names"], "parent": food["parent_id"],
                               "uses": food["active_recipe_count"], "processing_terms": PROCESSING.findall(name),
                               "possible_compound_or_formulated": compound,
                               "name_evidence_allergens": positive, "evidence_source": ANNEX_II,
                               "composition_status": "product_label_needed" if compound else "not_verified",
                               "cross_contact": "unknown", "dietary_safety": "unknown",
                               "review_flags": food["review_flags"]}
    role_evidence, exceptions = [], []
    for r in recipes:
        names = r["names"]
        ingredient_assessments = []
        component = bool(r["candidate_component"]) or bool(re.search(r"\b(?:oil|syrup)$", names.get("en", ""), re.I))
        ingredient_rows = r["ingredients"]
        party = {i["ingredient_id"] for i in ingredient_rows if i["role"] == "CORE"}
        fallback = {i["ingredient_id"] for i in ingredient_rows if i["role"] == "REQUIRED"}
        selected = (party or fallback) - SEASONING_IDS - PANTRY
        checked_flags = set(r["review_flags"])
        for i in ingredient_rows:
            food = foods[i["ingredient_id"]]
            named, mentioned = {}, {}
            for lang in ("zh-CN", "en"):
                labels = food["names"].get(lang, [])
                named[lang] = list(exact_terms(names.get(lang, ""), labels, lang))
                mentioned[lang] = [idx for idx, step in enumerate(steps[r["id"]][lang], 1)
                                   if next(exact_terms(step, labels, lang), None)]
            flags = []
            if i["role"] in ("OPTIONAL", "GARNISH", "SEASONING") and any(named.values()):
                flags.append("named_ingredient_role_needs_review")
            if i["role"] == "CORE" and not any(mentioned.values()):
                flags.append("core_unconfirmed_by_exact_step_name")
            checked_flags.update(flags)
            ingredient_assessments.append({"id": food["id"], "stored_role": i["role"], "name_matches": named,
                                          "step_numbers": mentioned, "flags": flags})
        if component and (not selected or names.get("en") == "Scallion Oil"):
            exceptions.append({"id": r["id"], "names": names, "stored_food_anchors": sorted(selected),
                               "evidence": ingredient_assessments, "disposition": "cooking_component_no_main_dish_expectation"})
        draft_id = (r["source_path"] or "").rsplit("/", 1)[-1]
        source_evidence = draft_index.get(draft_id, {})
        role_evidence.append({"id": r["id"], "names": names, "cuisine": r["cuisine_id"], "method": r["source_method"],
                              "component_signal": component, "ingredients": ingredient_assessments,
                              "flags": sorted(checked_flags), "status": "automated_evidence_pending_semantic_signoff",
                              "source_draft_id": source_evidence.get("draft_id"),
                              "source_allergen_status": source_evidence.get("allergen_status"),
                              "source_allergen_candidates": source_evidence.get("allergen_candidates", []),
                              "product_label_required_ids": sorted({i["ingredient_id"] for i in ingredient_rows
                                  if allergen_ledger[i["ingredient_id"]]["possible_compound_or_formulated"]}),
                              "dietary_safety": "unknown"})
    args.output.mkdir(parents=True, exist_ok=True)
    dump(args.output / "food-evidence.jsonl", allergen_ledger.values())
    dump(args.output / "role-evidence.jsonl", role_evidence)
    dump(args.output / "component-anchor-review.jsonl", exceptions)
    summary = {"ingredients": len(foods), "recipes": len(recipes),
               "ingredient_product_labels_needed": sum(r["possible_compound_or_formulated"] for r in allergen_ledger.values()),
               "recipe_linked_source_allergens": sum(r["source_draft_id"] is not None for r in role_evidence),
               "recipe_product_labels_needed": sum(bool(r["product_label_required_ids"]) for r in role_evidence),
               "explicit_safe_claims": 0, "flags": Counter(f for r in role_evidence for f in r["flags"])}
    (args.output / "semantic-summary.json").write_text(json.dumps(summary, indent=2) + "\n")
    print(summary)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("database", type=Path)
    parser.add_argument("inventory", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--drafts", type=Path)
    audit(parser.parse_args())
