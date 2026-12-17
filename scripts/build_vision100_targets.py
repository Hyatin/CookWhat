"""Rank a visually scoped 100-class target by active recipe frequency."""
import argparse
from collections import Counter
import json
from pathlib import Path

# Fixed family quotas preserve food groups that a single usage ranking would suppress.
POOLS = {
    "vegetable": (26, "onion potato carrot tomato bell_pepper celery zucchini eggplant spinach 黄瓜 pumpkin white_radish 豌豆 ingredient-ad3ce8a1dbe0c0f8 broccoli cauliflower white_cabbage green_bean asparagus bok_choy lotus_root lettuce 荷兰豆 winter_melon red_cabbage ingredient-04c88dcbf8d3528f beetroot sweet_potato"),
    "aromatic": (10, "garlic ginger scallion parsley shallot cilantro culinary_leek basil mint chives dill rosemary"),
    "fruit": (12, "lemon apple pear 凤梨 banana lime mango orange grape grapefruit coconut avocado plum pomegranate strawberry blueberry"),
    "protein": (22, "egg chicken_thigh pork_loin ground_pork chicken_breast pork_ribs beef pork_belly raw_peeled_shrimp shrimp bacon cod_fillet ingredient-d24634d0b359b3ad lamb_shoulder ingredient-0fdb97f0fc25cea6 beef_chuck chicken_wing whole_mussels pork salmon squid sausage oyster crab"),
    "fungi_legume_nut": (12, "mushroom shiitake tofu firm_tofu button_mushroom peanut ingredient-afdf577aa28480c9 ingredient-967124a1c936b236 enoki mung_bean_sprouts 木耳 毛豆 green_lentil almond cashew walnut"),
    "staple": (8, "rice uncooked_rice spaghetti ingredient-fed2bf6382ade64b chinese_wheat_noodles bread dumpling_wrappers egg_noodles pizza_dough rice_noodles"),
    "dairy": (6, "milk parmesan butter cream mozzarella plain_yogurt cheddar sour_cream cheese"),
    "distinct_seasoning": (4, "dried_chili star_anise bay_leaf cinnamon white_sesame_seed thyme"),
}

# Shared visual parents and state ambiguity must be explicit, not counted as matches.
FAMILY_EVIDENCE = {
    "vegetable": "visible identity; require source form when prepared, sliced or visually confusable",
    "aromatic": "visible identity with useful views; abstain where leaves or cuts are indistinguishable",
    "fruit": "visible identity; verify maturity and processing if visually uncertain",
    "protein": "visual hierarchy plus required cut/species/state corroboration when ambiguous; no animal or generic prepared-food labels",
    "fungi_legume_nut": "visible identity with morphology or package evidence; abstain where subtype is indistinguishable",
    "staple": "visual geometry and cooking state; packaging evidence when product identity is ambiguous",
    "dairy": "visual product candidate requires label or verified packaging evidence if visually indistinguishable",
    "distinct_seasoning": "recognizable whole or dried form; powdered or ambiguous forms require corroboration",
}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("inventory", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    with args.inventory.open() as stream:
        ontology = {r["ingredient_id"]:r for r in map(json.loads,stream)}
    rows = []
    for family,(count,keys) in POOLS.items():
        valid = [ontology[key] for key in keys.split() if key in ontology]
        valid.sort(key=lambda r:(-r["active_recipe_uses"],r["ingredient_id"]))
        if len(valid)<count:
            raise ValueError(f"{family}: {len(valid)}/{count} canonical IDs")
        for r in valid[:count]:
            label = {locale:next(name["name"] for name in names if name["primary"])
                     for locale,names in r["names"].items() if any(name["primary"] for name in names)}
            rows.append({"ingredient_id":r["ingredient_id"],"family":family,"labels":label,
                         "active_recipe_uses":r["active_recipe_uses"],"canonical_parent":r["parent_id"],
                         "evidence_requirement":FAMILY_EVIDENCE[family],
                         "baseline_source_box_images":r["upstream_box_image_candidates"],
                         "scope_status":"candidate_target"})
    rows.sort(key=lambda r:(-r["active_recipe_uses"],r["ingredient_id"]))
    assert len(rows)==len({r["ingredient_id"] for r in rows})==100
    assert all(r["labels"].get("en") and r["labels"].get("zh-CN") for r in rows)
    manifest={"version":1,"ontology_entities":len(ontology),"minimum_trained_and_inferable":100,
              "family_counts":dict(Counter(r["family"] for r in rows)),"targets":rows}
    args.output.write_text(json.dumps(manifest,ensure_ascii=False,indent=2)+"\n")
    print(json.dumps(manifest["family_counts"]))


if __name__=="__main__":
    main()
