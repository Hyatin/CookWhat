"""Audit OFF category candidates against name evidence, without asserting allergen safety."""
import argparse
from collections import Counter
import json
from pathlib import Path
import re
import sqlite3
import unicodedata

# Exact phrases are intentionally conservative. Unsupported categories remain in review.
MATCHES = {
    "whole_milk": "whole milk|vollemelk|volle melk|vollmilch|lait entier",
    "plain_yogurt": "plain yogurt|plain yoghurt|naturel yoghurt|naturjoghurt|yaourt nature",
    "unsalted_butter": "unsalted butter|ongezouten boter|ungesalzene butter|beurre doux",
    "cod_fillet": "cod fillets?|kabeljauwfilets?|dorschfilets?|kabeljaufilets?|filets? de cabillaud",
    "coconut_milk": "coconut milk|kokosmelk|kokosmilch|lait de coco",
    "rice_noodle": "rice noodles?|rijstnoedels?|reisnudeln|nouilles de riz",
    "soy_sauce": "soy sauce|soya sauce|sojasaus|sojasauce|sauce soja|sauce de soja",
    "sesame_oil": "sesame oil|sesamolie|sesamol|huile de sesame",
    "firm_tofu": "firm tofu|stevige tofu|fester tofu|tofu ferme",
    "silken_tofu": "silken tofu|zijde tofu|seidentofu|tofu soyeux",
    "frozen_green_peas": "frozen green peas|diepvries doperwten|petits pois surgeles",
    "all_purpose_flour": "all purpose flour|farine tout usage",
    "green_lentil": "green lentils?|groene linzen|grune linsen|lentilles vertes",
}
EXCLUSIONS = re.compile(
    r"\b(?:with|flavou?red|flavou?r|style|mix|met|smaak|mit|geschmack|avec|aromatise|panierte|"
    r"breaded|pane|marinated|gemarineerd|mariniert|marine|ready meal|kit|powder|poeder|pulver|poudre)\b")


def normalized(name):
    value = unicodedata.normalize("NFKD", name.casefold())
    return re.sub(r"[^a-z0-9]+", " ", "".join(c for c in value if not unicodedata.combining(c))).strip()


def audit(source, report):
    rules = {key: re.compile(r"\b(?:" + value + r")\b") for key, value in MATCHES.items()}
    counts = Counter()
    with sqlite3.connect(source.resolve().as_uri() + "?mode=ro", uri=True) as db, report.open("w") as out:
        for gtin, ingredient, name, translations in db.execute(
            "SELECT gtin,ingredient_id,product_name,multilingual_names FROM products "
            "WHERE ingredient_mapping_status='category_candidate' ORDER BY gtin"
        ):
            names = sorted({normalized(n) for n in [name, *json.loads(translations).values()]})
            rule = rules.get(ingredient)
            corroborating = [n for n in names if rule and rule.search(n)]
            conflicts = [n for n in names if EXCLUSIONS.search(n) or
                         any(other != ingredient and pattern.search(n) for other, pattern in rules.items())]
            if ingredient == "soy_sauce" and any("light soy sauce" in n for n in names):
                conflicts.append("specific light soy sauce identity")
            status = "name_category_agree" if corroborating and not conflicts else "needs_confirmation"
            counts[status] += 1
            out.write(json.dumps({"gtin": gtin, "suggested_ingredient_id": ingredient, "status": status,
                                  "name_evidence": corroborating, "conflicts": conflicts,
                                  "identity_verified": False, "allergen_safety_inferred": False},
                                 ensure_ascii=False) + "\n")
    return dict(counts)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("index", type=Path)
    parser.add_argument("report", type=Path)
    args = parser.parse_args()
    print(json.dumps(audit(args.index, args.report)))
