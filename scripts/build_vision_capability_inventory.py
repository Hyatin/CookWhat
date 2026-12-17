"""Build the auditable vision capability and data-gap inventory from the canonical catalog."""
import argparse
from collections import Counter, defaultdict
from contextlib import closing
import json
from pathlib import Path
import re
import sqlite3

MODES = {"visual": "direct_visual_candidate",
         "text": "ocr_or_gtin_then_confirm",
         "ambiguous": "user_confirmation_required"}
STATE = re.compile(r"\b(raw|cooked|frozen|dried|ground|powder|canned|jarred|peeled|sliced|"
                   r"pickled|fermented|smoked|preserved|paste|packaged)\b")


def inventory(catalog, taxonomy, source_counts, output):
    entries = {row["ingredient_id"]: row for row in taxonomy["classes"]}
    names = defaultdict(lambda: defaultdict(list))
    with closing(sqlite3.connect(catalog.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        ingredients = dict(db.execute("SELECT id,parent_id FROM ingredients"))
        for key, locale, name, primary in db.execute(
            "SELECT ingredient_id,locale,name,is_primary FROM ingredient_names "
            "ORDER BY is_primary DESC, locale, name"
        ):
            names[key][locale].append({"name": name, "primary": bool(primary)})
        active_usage = dict(db.execute(
            "SELECT ri.ingredient_id,count(DISTINCT ri.recipe_id) FROM recipe_ingredients ri "
            "JOIN recipe_variants rv ON rv.id=ri.recipe_id AND rv.status='active' GROUP BY ri.ingredient_id"
        ))
        active_recipes = db.execute("SELECT count(*) FROM recipe_variants WHERE status='active'").fetchone()[0]
    modes = Counter()
    gaps = []
    with output.open("w") as stream:
        for key, parent in sorted(ingredients.items()):
            definition = entries.get(key)
            parent_def = entries.get(parent)
            primary = " ".join(n["name"].lower() for n in names[key].get("en", ()) if n["primary"])
            hints = sorted(set(STATE.findall(primary)))
            if definition:
                mode, basis = MODES[definition["evidence_mode"]], "existing_visual_taxonomy"
            elif parent_def and parent_def["evidence_mode"] == "visual" and not hints:
                mode, basis = "parent_level_candidate_only", "canonical_parent_and_existing_taxonomy"
            else:
                mode, basis = "visual_capability_unreviewed", "no_verified_visual_specificity"
            modes[mode] += 1
            row = {"ingredient_id": key, "parent_id": parent, "names": names[key],
                   "mode": mode, "mode_basis": basis, "processing_name_hints": hints,
                   "packaged_identity_requires_ocr_gtin_or_confirmation": True,
                   "visual_equivalence_group": None, "confusion_group": None,
                   "active_recipe_uses": active_usage.get(key, 0), "upstream_box_image_candidates": source_counts.get(key, 0),
                   "validated_visual_class": False}
            stream.write(json.dumps(row, ensure_ascii=False) + "\n")
            if row["active_recipe_uses"] and row["upstream_box_image_candidates"] == 0:
                gaps.append({"ingredient_id": key, "name_en": primary, "mode": mode,
                             "active_recipe_uses": row["active_recipe_uses"]})
    return {"entities": len(ingredients), "active_recipes": active_recipes, "modes": modes,
            "taxonomy_ids_missing_from_catalog": sorted(entries.keys() - ingredients.keys()),
            "high_priority_no_box_candidates": sorted(gaps, key=lambda x: (-x["active_recipe_uses"], x["ingredient_id"])),
            "validated_visual_classes": 0}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("catalog", "taxonomy", "evidence_audit", "output"):
        parser.add_argument(name, type=Path)
    args = parser.parse_args()
    print(json.dumps(inventory(args.catalog, json.loads(args.taxonomy.read_text()),
                              json.loads(args.evidence_audit.read_text())["class_image_counts"], args.output),
                     ensure_ascii=False, indent=2))
