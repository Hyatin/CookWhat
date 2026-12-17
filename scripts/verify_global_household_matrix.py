"""Resumable cross-pantry matrix with an independent stored-use comparison."""
import argparse
from collections import Counter, defaultdict
from itertools import combinations
import hashlib
import json
from pathlib import Path
import random

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from backend.app.domain.schemas import RecommendationRequest
from backend.app.recommendation.engine import RecommendationEngine

PANTRIES = {
    "vegetables": ("potato tomato onion carrot cabbage broccoli cauliflower spinach eggplant zucchini "
                   "bell_pepper 黄瓜 celery bok_choy culinary_leek white_radish green_bean 豌豆 pumpkin "
                   "ingredient-ad3ce8a1dbe0c0f8 ingredient-ea5466443a31695f lotus_root 荷兰豆"),
    "proteins": ("egg beef pork chicken chicken_thigh chicken_breast ground_pork 牛肉末 pork_belly pork_ribs "
                 "pork_loin ingredient-0fdb97f0fc25cea6 bacon tofu firm_tofu shrimp raw_peeled_shrimp "
                 "cod_fillet ingredient-d24634d0b359b3ad lamb_shoulder ingredient-ea96c272031c8527 canned_white_beans "
                 "green_lentil paneer"),
    "starches": ("rice uncooked_rice spaghetti ingredient-fed2bf6382ade64b chinese_wheat_noodles noodles "
                 "bread all_purpose_flour dumpling_wrappers risotto_rice rice_noodle bulgur"),
    "dairy": ("milk plain_yogurt cream unsalted_butter parmesan mozzarella cheddar ingredient-69820c3b15fb7e98"),
    "fruit_nuts": "apple lemon banana walnut peanut ground_almonds raisins",
    "mushrooms": "mushroom shiitake button_mushroom ingredient-afdf577aa28480c9",
    "flavor_pantry": ("garlic ginger scallion cilantro parsley mint coconut_milk canned_tomatoes tomato_paste "
                      "vegetable_stock chicken_stock light_soy_sauce sesame_oil fish_sauce doubanjiang "
                      "ground_cumin garam_masala cooking_oil salt sugar lemon_juice mayonnaise"),
}
GROUPS = ("can_cook_now", "add_few_ingredients", "related")
TOOLS = ["pot", "wok", "frying_pan", "saucepan", "oven"]


def cases(valid_ids):
    categories = {key: sorted(set(values.split()) & valid_ids) for key, values in PANTRIES.items()}
    keys = sorted({food for values in categories.values() for food in values})
    category_of = {food: key for key, values in categories.items() for food in values}
    rng = random.Random(65026)
    triple_groups = defaultdict(list)
    for foods in combinations(keys, 3):
        triple_groups[tuple(sorted(category_of[f] for f in foods))].append(foods)
    for rows in triple_groups.values():
        rng.shuffle(rows)
    triples = []
    while len(triples) < 5000:
        for key in sorted(triple_groups):
            if triple_groups[key]:
                triples.append(triple_groups[key].pop())
                if len(triples) == 5000:
                    break
    fridge = set()
    while len(fridge) < 2000:
        available = keys if len(fridge) % 4 == 0 else sorted(set(keys) - set(categories["flavor_pantry"]))
        fridge.add(tuple(sorted(rng.sample(available, rng.randint(4, 12)))))
    rows = [("pair", foods) for foods in combinations(keys, 2)]
    rows += [("triple", foods) for foods in triples]
    rows += [("fridge", foods) for foods in sorted(fridge)]
    return categories, rows


def output_card(dish):
    v = dish.selected_variant
    return {"id": v.recipe_id, "dish": dish.dish_id, "name": dish.dish_name,
            "uses": v.used_selected_ids, "core_coverage": v.core_coverage,
            "missing_main": sorted(v.missing_primary_ids),
            "missing_aux": [m.ingredient_id for m in v.missing_ingredients if m.ingredient_id not in v.missing_primary_ids],
            "missing_seasonings": [m.ingredient_id for m in v.missing_seasonings],
            "missing_equipment": v.missing_equipment, "component": v.component}


def audit(args):
    ingredients = {row["id"]: row for row in map(json.loads, (args.inventory / "ingredients.jsonl").open())}
    recipes = {row["id"]: row for row in map(json.loads, (args.inventory / "recipes.jsonl").open())}
    categories, matrix = cases(ingredients.keys())
    args.output.mkdir(parents=True, exist_ok=True)
    # Isolate checkpoints by exact database, recipe semantics, code revision and partition.
    signature = hashlib.sha256()
    for path in (args.database, args.inventory / "recipes.jsonl", Path(__file__),
                 *sorted(Path("backend/app/recommendation").glob("*.py"))):
        with path.open("rb") as stream:
            signature.update(hashlib.file_digest(stream, "sha256").digest())
    digest = signature.hexdigest()
    manifest = args.output / f"matrix-{args.parts}.json"
    manifest.write_text(json.dumps({"input_signature": digest, "pantries": categories,
                                   "counts": Counter(k for k, _ in matrix)}, indent=2, ensure_ascii=False) + "\n")
    stage = args.output / f"{digest[:12]}-{args.part}-of-{args.parts}.jsonl"
    done = set()
    if stage.exists():
        with stage.open("rb+") as f:
            while line := f.readline():
                if not line.endswith(b"\n"):
                    f.seek(-len(line), 1)
                    f.truncate()
                    break
                done.add(json.loads(line)["case"])
    postings = defaultdict(set)
    for rid, row in recipes.items():
        for item in row["ingredients"]:
            if item["role"] in {"CORE", "REQUIRED"}:
                postings[item["ingredient_id"]].add(rid)
    db = create_engine("sqlite:///" + args.database.resolve().as_uri() + "?mode=ro&uri=true")
    with Session(db) as session:
        engine = RecommendationEngine.from_readonly_catalog(session)
    with stage.open("a", encoding="utf-8", buffering=1) as stream:
        for case in range(args.part, len(matrix), args.parts):
            if case in done:
                continue
            kind, foods = matrix[case]
            expected = set.intersection(*(postings[key] for key in foods))
            related = Counter(rid for food in foods for rid in postings[food])
            traces = {rid: {} for rid in expected}
            result = engine.recommend(RecommendationRequest(list(foods), user_equipment=TOOLS),
                                      include_unavailable=False, include_related=True, explain=traces)
            top = {group: [output_card(d) for d in getattr(result, group)[:10]] for group in GROUPS}
            cards = [c for group in top.values() for c in group]
            target_uses = 2 if kind == "fridge" else len(foods)
            usable = [c["id"] for c in cards if not c["component"] and len(c["uses"]) >= target_uses]
            if not cards:
                observation = "no_results"
            elif usable:
                observation = "multi_input_top10"
            elif expected and all(x.get("reason") in {"no_index_match", "no_relevant_food"} for x in traces.values()):
                observation = "stored_full_use_not_recalled"
            elif expected:
                observation = "stored_full_use_outside_top10_or_roles"
            else:
                observation = "no_full_use_evidence_check_content_or_ontology"
            stream.write(json.dumps({"case": case, "kind": kind, "inputs": foods, "observation": observation,
                                     "top10": top, "qualifying_ids": usable, "stored_full_use_ids": sorted(expected),
                                     "stored_use_trace": Counter(x.get("reason") for x in traces.values()),
                                     "related_by_stored_use": sorted(related.items(), key=lambda x: (-x[1], x[0]))[:10]},
                                    ensure_ascii=False, separators=(",", ":")) + "\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("database", type=Path)
    parser.add_argument("inventory", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--part", type=int, default=0)
    parser.add_argument("--parts", type=int, default=1)
    args = parser.parse_args()
    if not 0 <= args.part < args.parts:
        parser.error("part must be between zero and parts minus one")
    audit(args)
