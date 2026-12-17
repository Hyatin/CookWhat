"""Re-evaluate existing low-coverage cases and keep traceable root-cause evidence."""
import argparse
from collections import Counter
import json
from pathlib import Path

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from backend.app.domain.schemas import RecommendationRequest
from backend.app.recommendation.engine import RecommendationEngine
from backend.app.recommendation.relevance import AUXILIARIES, SEASONING_IDS
from scripts.verify_global_household_matrix import GROUPS, TOOLS, output_card


def classify(foods, evidence):
    ranked = [e for e in evidence if e["trace"].get("rank")]
    primary = [e for e in ranked if set(foods) <= set(e["main"])]
    if not ranked:
        reasons = {e["trace"].get("reason") for e in evidence}
        if reasons & {"explicit_filter", "dietary_exclusion", "excluded_ingredient"}:
            return "filtered"
        if reasons & {"no_index_match", "no_relevant_food"}:
            return "recall_or_role_review"
        return "variant_selection_review"
    if primary:
        food_dishes = [e for e in primary if not e["component"]]
        if not food_dishes:
            return "component_not_preferred"
        if all(e["trace"].get("group") == "NOT_AVAILABLE" for e in food_dishes):
            return "feasibility_and_order_review"
        if min(e["trace"]["rank"] for e in food_dishes) > 10:
            return "ordering_review"
        return "main_foods_visible"
    if set(foods) & SEASONING_IDS:
        return "pantry_seasoning_not_a_main_food"
    if set(foods) & AUXILIARIES:
        return "supporting_ingredient_not_a_main_food"
    if any(set(foods) <= set(e["main"] + e["supporting"]) for e in ranked):
        return "supporting_role_needs_semantic_review"
    if any(e["trace"].get("reason") == "other_variant_or_group" for e in evidence):
        return "variant_selection_or_role_review"
    if any(any(food not in e["main"] and food in e["supporting"] for food in foods) for e in ranked):
        return "role_or_selected_food_semantics_review"
    return "food_identity_or_role_review"


def run(database, saved_matrix, baseline_inventory, output):
    db = create_engine("sqlite:///" + database.resolve().as_uri() + "?mode=ro&uri=true")
    with Session(db) as session:
        engine = RecommendationEngine.from_readonly_catalog(session)
    counts = Counter()
    with baseline_inventory.open() as stream:
        baseline_ingredients = {r["id"]: {i["ingredient_id"] for i in r["ingredients"]
                                        if i["role"] not in {"OPTIONAL", "GARNISH"}}
                                for r in map(json.loads, stream)}
    with saved_matrix.open() as source, output.open("w") as stream:
        for line in source:
            before = json.loads(line)
            if before["observation"] != "stored_full_use_outside_top10_or_roles":
                continue
            foods = before["inputs"]
            traces = {rid: {} for rid in before["stored_full_use_ids"]}
            result = engine.recommend(RecommendationRequest(foods, user_equipment=TOOLS),
                                      include_unavailable=False, include_related=True, explain=traces)
            evidence, top10 = [], {}
            for group in GROUPS:
                cards = getattr(result, group)
                top10[group] = [dict(output_card(d), supporting=d.selected_variant.supporting_selected_ids)
                                for d in cards[:10]]
                for dish in cards:
                    v = dish.selected_variant
                    if v.recipe_id in traces:
                        evidence.append({"id": v.recipe_id, "trace": traces[v.recipe_id],
                                         "main": list(v.used_selected_ids), "supporting": list(v.supporting_selected_ids),
                                         "component": v.component})
            seen = {e["id"] for e in evidence}
            evidence.extend({"id": rid, "trace": trace, "main": [], "supporting": [], "component": None}
                            for rid, trace in traces.items() if rid not in seen)
            triage = classify(foods, evidence)
            after_main = [c["id"] for group in top10.values() for c in group
                          if not c["component"] and set(foods) <= set(c["uses"])]
            after_explained = [c["id"] for group in top10.values() for c in group
                               if not c["component"] and set(foods) <= set(c["uses"] + c["supporting"])]
            before_explained = [c["id"] for group in before["top10"].values() for c in group
                                if not c["component"] and set(foods) <= set(c["uses"]) | baseline_ingredients[c["id"]]]
            counts["before_all_main_and_supporting_top10"] += bool(before_explained)
            counts[triage] += 1
            counts["cases"] += 1
            counts["all_main_top10"] += bool(after_main)
            counts["all_main_and_supporting_top10"] += bool(after_explained)
            stream.write(json.dumps({"case": before["case"], "foods": foods, "triage": triage,
                                     "direct_recipe_evidence": evidence, "before_top10": before["top10"],
                                     "after_top10": top10, "all_main_top10_ids": after_main,
                                     "before_all_recorded_uses_top10_ids": before_explained,
                                     "all_recorded_uses_top10_ids": after_explained}, ensure_ascii=False) + "\n")
    output.with_suffix(".summary.json").write_text(json.dumps(counts, indent=2) + "\n")
    print(counts)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("database", type=Path)
    parser.add_argument("saved_matrix", type=Path)
    parser.add_argument("baseline_inventory", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    run(args.database, args.saved_matrix, args.baseline_inventory, args.output)
