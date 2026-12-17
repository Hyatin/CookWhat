"""Fill a frozen acquisition deficit roster using license-screened source images."""
import argparse
import json
from pathlib import Path
import sys
import time
from urllib.error import HTTPError, URLError

from scripts.acquire_vision100_commons import download, plan


ALIASES = {
    "garlic": ["raw garlic bulbs cloves", "garlic peeled cloves", "Knoblauch Zehen", "Ail gousses"],
    "ginger": ["raw ginger rhizome root", "fresh sliced ginger", "Ingwer Wurzel", "Gingembre racine"],
    "scallion": ["scallion green onions bunch", "spring onions raw chopped", "Frühlingszwiebel roh",
                "oignon nouveau cru"],
    "ground_pork": ["raw ground minced pork", "Schweinehackfleisch roh", "porc haché cru"],
    "firm_tofu": ["plain raw firm tofu block", "firm tofu cubes uncooked", "tofu ferme nature"],
    "white_radish": ["harvested daikon radish root", "raw daikon sliced", "Rettich weiß roh"],
    "chicken_thigh": ["raw boneless chicken thighs meat", "raw chicken thigh pieces", "cuisses poulet crues"],
    "ingredient-fed2bf6382ade64b": ["uncooked dry pasta durum wheat", "dried pasta shapes", "pâtes sèches crues"],
    "ingredient-ad3ce8a1dbe0c0f8": ["raw napa cabbage whole cut", "Chinese cabbage head",
                                     "chou chinois cru", "Chinakohl roh"],
}
CATEGORIES = {"garlic": ["Garlic bulbs", "Garlic cloves", "Garlic as food"],
              "ginger": ["Ginger as food", "Ginger rhizomes"], "scallion": ["Scallions", "Spring onions"]}

DELIVERY_CATEGORIES = {
    "firm_tofu": ["Firm tofu", "Tofu"],
    "chinese_wheat_noodles": ["Chinese noodles", "Uncooked noodles"],
    "dumpling_wrappers": ["Jiaozi preparation", "Dumpling wrappers"],
    "lamb_shoulder": ["Lamb shoulder", "Lamb cuts"],
    "ingredient-8cdd21aa5fee8dd4": ["Fennel bulbs", "Fennel as food"],
    "boneless_chicken_thigh": ["Chicken thighs", "Raw chicken meat"],
    "ingredient-2881dc7de3c9028b": ["Celtuce", "Lactuca sativa var. angustana"],
    "peeled_shrimp": ["Peeled shrimps", "Shrimps as food"],
    "italian_fennel_sausage": ["Italian sausage", "Salsiccia"],
    "cooked_sliced_ham": ["Sliced ham", "Cooked ham"],
    "去壳核桃": ["Walnut kernels", "Walnuts as food"],
    "dried_wood_ear": ["Dried wood ear mushrooms", "Auricularia as food"],
    "chinese_cured_pork_belly": ["Lap yuk", "Chinese cured meat"],
    "ingredient-ea5466443a31695f": ["Sweet corn kernels", "Corn kernels"],
}


def load(path):
    return json.loads(path.read_text())


def freeze(coverage, profiles, cap):
    roster = []
    for row in coverage["per_target"]:
        name = row["ingredient_id"]
        shortfall = max(0, cap-row["source_candidate_images"])
        if not shortfall:
            continue
        extra = profiles["commons_file_search_v2"].get(name, {}).get("queries", [])
        english, chinese = row["labels"]["en"], row["labels"]["zh-CN"]
        configured = profiles["commons"].get(name, [])
        queries = list(dict.fromkeys([*ALIASES.get(name, []), *extra, english+" raw ingredient", chinese+" 食材"]))
        # Fill very sparse classes first; use frequency to prioritize within each band.
        roster.append({"id":name,"existing":row["source_candidate_images"],"gap":shortfall,
                       "uses":row["active_recipe_uses"],"queries":queries,
                       "categories":list(dict.fromkeys([*CATEGORIES.get(name, []), *configured]))})
    return sorted(roster,key=lambda r:(min(r["existing"]//10, 5), -r["uses"],r["id"]))


def run(args):
    args.output.mkdir(parents=True,exist_ok=True)
    roster = args.output/"deficit-roster.json"
    if not roster.exists():
        roster.write_text(json.dumps(freeze(load(args.coverage),load(args.profiles),args.quota),
                                     ensure_ascii=False,indent=2))
    files = args.output/"selections"
    files.mkdir(exist_ok=True)
    records, quotas = [], {}
    search_retry_at = 0
    for entry in load(roster):
        name=entry["id"]
        quotas[name]=entry["gap"]
        selection=files/(name+".json")
        if not selection.exists():
            found={}
            jobs=[*[(q, {}) for q in entry["categories"]], *[("", {"queries":[q]}) for q in entry["queries"]]]
            for cat, query in jobs:
                try:
                    pages = 0 if query and time.monotonic() < search_retry_at else args.pages
                    for item in plan({name}, {name:[cat]} if cat else {},
                                     {name:query} if query else {}, pages=pages, route_cache=args.route_cache):
                        found.setdefault(item["source_asset_id"],item)
                except (HTTPError,URLError,TimeoutError,ValueError) as error:
                    if query and "cirrussearch-too-busy-error" in str(error):
                        search_retry_at = time.monotonic() + 120
                    print(f"{name}: {error}",file=sys.stderr,flush=True)
                time.sleep(.2)
            temporary=selection.with_suffix(".tmp")
            temporary.write_text(json.dumps(list(found.values()),ensure_ascii=False))
            temporary.replace(selection)
            print(f"{name}: {len(found)} eligible discoveries; shortfall {entry['gap']}",flush=True)
        records.extend(load(selection))
        if len(quotas) % args.download_every == 0:
            download(args.output,records,args.exclude,args.workers,quotas)
            records=[]
    if records:
        download(args.output,records,args.exclude,args.workers,quotas)


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    for name in ("coverage","profiles","output"):
        parser.add_argument(name,type=Path)
    parser.add_argument("--exclude",type=Path,action="append",default=[])
    parser.add_argument("--quota",type=int,default=200)
    parser.add_argument("--pages",type=int,default=4)
    parser.add_argument("--route-cache",type=Path)
    parser.add_argument("--download-every",type=int,default=4)
    parser.add_argument("--workers",type=int,default=2)
    run(parser.parse_args())
