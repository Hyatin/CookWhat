"""Preserve the distinction between automated evidence and editorial sign-off."""
import argparse
from collections import Counter
import json
from pathlib import Path


def load(path):
    with path.open() as stream:
        return list(map(json.loads, stream))


def write(path, rows):
    with path.open("w") as stream:
        for row in rows:
            stream.write(json.dumps(row, ensure_ascii=False) + "\n")


def record(original, reviewed, evidence, output, edit_reports):
    baseline, candidate = ({r["id"]: r for r in load(folder / "recipes.jsonl")} for folder in (original, reviewed))
    assert baseline.keys() == candidate.keys()
    decisions = {r["id"]: r for r in load(evidence / "role-evidence.jsonl")}
    verified_exceptions = {
        row["recipe_id"]: row for row in json.loads((evidence / "verified-diagnostics.json").read_text())
    }
    edits = {}
    for path in edit_reports:
        for change in json.loads(path.read_text())["changes"]:
            if "recipe_id" in change:
                edits.setdefault(change["recipe_id"], []).append(change)
    recipe_status = []
    for rid, recipe in candidate.items():
        previous_core = [i["ingredient_id"] for i in baseline[rid]["ingredients"] if i["role"] == "CORE"]
        current_core = [i["ingredient_id"] for i in recipe["ingredients"] if i["role"] == "CORE"]
        title_evidence = decisions[rid]["ingredients"]
        reviewed_component = verified_exceptions.get(rid, {}).get("disposition", "").startswith("component_")
        if current_core and not previous_core:
            status = "core_restored_by_editorial_edit"
        elif current_core:
            status = "stored_core_retained"
        elif reviewed_component:
            status = "component_without_core_confirmed"
        elif recipe["candidate_component"]:
            status = "component_signal_pending_confirmation"
        else:
            status = "required_role_fallback_pending_core_review"
        recipe_status.append({"recipe_id": rid, "names": recipe["names"], "previous_core": previous_core,
                              "current_core": current_core, "status": status, "editorial_edits": edits.get(rid, []),
                              "required_candidates": [i for i in title_evidence if i["stored_role"] == "REQUIRED"
                                                      and any(i["name_matches"].values())],
                              "full_role_signoff": "pending"})
    food_status = []
    for row in load(evidence / "food-evidence.jsonl"):
        row["product_label_evidence"] = "not_supplied"
        row["grade"] = ("product_specific_evidence_needed" if row["possible_compound_or_formulated"]
                        else "identity_name_indicates_allergen" if row["name_evidence_allergens"]
                        else "no_positive_name_evidence")
        row["safe_for_restricted_diet"] = "unknown"
        food_status.append(row)
    write(output / "recipe-role-status.jsonl", recipe_status)
    write(output / "original-no-core-278.jsonl", (r for r in recipe_status if not r["previous_core"]))
    write(output / "allergen-evidence-grade.jsonl", food_status)
    summary = {"recipe_roles": Counter(r["status"] for r in recipe_status),
               "original_no_core": Counter(r["status"] for r in recipe_status if not r["previous_core"]),
               "food_evidence_grades": Counter(r["grade"] for r in food_status)}
    (output / "review-status-summary.json").write_text(json.dumps(summary, indent=2) + "\n")
    print(summary)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("original_inventory", type=Path)
    parser.add_argument("candidate_inventory", type=Path)
    parser.add_argument("evidence", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("edits", nargs="+", type=Path)
    args = parser.parse_args()
    record(args.original_inventory, args.candidate_inventory, args.evidence, args.output, args.edits)
