"""Preserve original targets and rank additional canonical household ingredients."""
import argparse
import json
from pathlib import Path
import re


EXCLUDE = re.compile(r"^(salt|water|ice|sugar|[水])$|(?:stock|broth|flavouring|flavoring|extract|seasoning mix|food coloring|cooking oil|milk powder|baking powder|yeast|gelatin)", re.I)


def build(inventory, original):
    base = json.loads(original.read_text())["targets"]
    ids = {r["ingredient_id"] for r in base}
    with inventory.open() as stream:
        ontology = list(map(json.loads, stream))
    remaining = []
    for row in ontology:
        if row["ingredient_id"] in ids:
            continue
        labels = {locale: next((n["name"] for n in names if n["primary"]), None)
                  for locale,names in row["names"].items()}
        if not labels.get("en") or not labels.get("zh-CN") or EXCLUDE.search(labels["en"]):
            continue
        mode = row["mode"]
        route = ("direct_visual_candidate" if mode == "direct_visual_candidate"
                 else "identity_and_state_review_required")
        lower = labels["en"].lower()
        if mode=="ocr_or_gtin_then_confirm" or any(word in lower.split() for word in
                ("oil","sauce","wine","flour","powder","vinegar","paste","juice","starch","mustard","syrup","canned")):
            route = "ocr_or_gtin_corroboration_required"
        remaining.append({"ingredient_id":row["ingredient_id"],"family":"additional_household",
                          "labels":labels,"active_recipe_uses":row["active_recipe_uses"],
                          "canonical_parent":row["parent_id"],"evidence_requirement":route,
                          "visual_capability_mode":mode,
                          "baseline_source_box_images":row["upstream_box_image_candidates"],
                          "scope_status":"candidate_target"})
    rank={"direct_visual_candidate":0,"identity_and_state_review_required":1,"ocr_or_gtin_corroboration_required":2}
    remaining.sort(key=lambda r:(rank[r["evidence_requirement"]],-r["active_recipe_uses"],r["ingredient_id"]))
    # Retain high-use packaged staples in the hybrid scope, with evidence requirements.
    supported=[r for r in remaining if r["evidence_requirement"]!="ocr_or_gtin_corroboration_required"]
    package=sorted((r for r in remaining if r["evidence_requirement"]=="ocr_or_gtin_corroboration_required"),
                   key=lambda r:(-r["active_recipe_uses"],r["ingredient_id"]))
    added=supported[:180]+package[:20]
    assert len({r["ingredient_id"] for r in base+added})==300
    return {"version":1,"ontology_entities":len(ontology),"program_target":300,
            "early_beta_by_product_gate":True,"targets":base+added}


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    for name in ("inventory","original","output"):
        p.add_argument(name,type=Path)
    a=p.parse_args()
    a.output.write_text(json.dumps(build(a.inventory,a.original),ensure_ascii=False,indent=2)+"\n")
