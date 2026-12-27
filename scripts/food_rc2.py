"""Private crosswalk audit. No source prose in exported findings."""

import ast
import csv
import json
import random
import re
import sqlite3
import sys
from collections import Counter, defaultdict
from pathlib import Path

from scripts.catalog_143 import REVIEW, digest

BASE = "5136728bbf1858a941914a9f964b3fe90a87ad82a615348d2b1e2f7735548dc9"
FOODS = {
    "orange juice",
    "cream of mushroom soup",
    "bread",
    "chicken stock",
    "breadcrumbs",
    "red potatoes",
    "egg whites",
    "sliced mushrooms",
    "yeast",
    "pineapple juice",
    "baby carrots",
    "yellow cake mix",
    "milk",
    "potatoes",
    "eggs",
}
SEAS = {
    "vegetable oil",
    "balsamic vinegar",
    "garlic salt",
    "sesame oil",
    "italian seasoning",
    "almond extract",
    "olive oil",
}


def parse(x):
    if x.startswith("c("):
        x = x[2:-1]
    return next(csv.reader([x], escapechar="\\", skipinitialspace=True))


def diff(a, b, r):
    if len(r) != len(b):
        return []
    it = iter(r)
    if not all(x in it for x in a):
        return []
    return list((Counter(r) - Counter(a)).elements())


def lines(path):
    with open(path) as stream:
        yield from map(json.loads, stream)


def analyze(path, rawfile):
    if digest(path) != BASE:
        raise ValueError("RC1 required")
    db = sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)
    q = db.execute
    names = defaultdict(set)
    for name, key in q(
        "select lower(name),ingredient_id from ingredient_names where locale='en'"
    ):
        names[name].add(key)
    raw = {i: (parse(a), parse(b), parse(s)) for i, a, b, s in lines(rawfile)}
    rs = {i: ast.literal_eval(a) for i, a, s in lines(rawfile + ".research")}
    rows = defaultdict(list)
    for i, k, n, u in q(
        "select recipe_id,ingredient_id,quantity,unit from recipe_ingredients"
    ):
        rows[i].append((k, n, u))
    counts = Counter()
    groups = defaultdict(list)
    findings = {}
    patch = []
    for i, s, status in q(
        "select recipe_id,raw_json,status from phase_ii_frozen_recipe join recipe_variants on recipe_id=id order by recipe_id"
    ):
        if i not in raw:
            continue
        a, b, steps = raw[i]
        gap = len(b) - len(a)
        if gap <= 0:
            continue
        d = json.loads(s)
        if a != d["ingredients"] or b != d["quantities"]:
            raise ValueError(i)
        counts["gap_" + str(gap)] += 1
        counts["steps_differ"] += steps != d["steps"]
        counts["NA_only_excess_tail"] += all(x == "NA" for x in b[len(a) :])
        counts["numeric_extra_tail"] += any(x != "NA" for x in b[len(a) :])
        counts["duplicate_label"] += len(set(a)) != len(a)
        counts["no_amount"] += all(n is None for _, n, u in rows[i])
        counts["amount_no_unit"] += any(n is not None and not u for _, n, u in rows[i])
        counts["unit_no_amount"] += any(u and n is None for _, n, u in rows[i])
        counts["raw_duplicate_quantity"] += len(set(b)) < len(b)
        r = rs.get(i, [])
        m = diff(a, b, r)
        group = (
            "absent"
            if not r
            else "conflict"
            if not m
            else "single"
            if gap == 1
            else "multiple"
        )
        groups[group].append(i)
        text = " ".join(steps).lower()
        evidence = [
            x for x in m if re.search(r"(?<!\w)" + re.escape(x) + r"(?!\w)", text)
        ]
        counts["step_support"] += bool(evidence)
        counts["shift_if_zipped"] += bool(m and r[: len(a)] != a)
        counts["repeat_extra"] += any(x in a for x in m)
        counts["all_na"] += all(x == "NA" for x in b)
        action = "review"
        if status != "active" or i in REVIEW:
            action = "rc1"
        elif (
            m
            and len(m) == len(evidence)
            and len(set(m)) == len(m)
            and not set(m) & set(a)
            and steps == d["steps"]
            and len(rows[i]) == len(a)
            and all(x in FOODS | SEAS and len(names[x]) == 1 for x in m)
            and not re.search(
                r"\b(optional|alternatively|substitute|garnish|or|desired|instead|omit)\b",
                text,
            )
        ):
            keys = [next(iter(names[x])) for x in m]
            if len(set(keys)) == len(keys) and not set(keys) & {v[0] for v in rows[i]}:
                for key, x in zip(keys, m):
                    patch.append(
                        [
                            i,
                            key,
                            "OPTIONAL"
                            if i == 4426
                            and x == "almond extract"
                            and "almond extract, if using" in text
                            else "REQUIRED"
                            if x in FOODS
                            else "SEASONING",
                        ]
                    )
                action = "restore"
        findings[i] = [
            i,
            group,
            len(a),
            len(b),
            len(r),
            len(evidence),
            int(any(n is not None and not u for _, n, u in rows[i])),
            action,
        ]
    rng = random.Random(14302)
    sample = {i for g in sorted(groups) for i in rng.sample(groups[g], 50)}
    assert len(raw) == 18695 and len(findings) == 12585 and len(sample) == 200
    db.close()
    print(
        dict(counts),
        {g: len(v) for g, v in groups.items()},
        Counter(x[-1] for x in findings.values()),
        len(patch),
    )
    print(Counter((findings[i][1], bool(findings[i][5])) for i in sample))
    with open(sys.argv[3], "w") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(
            [
                "recipe_id",
                "stratum",
                "food_count",
                "quantity_count",
                "research_count",
                "step_hits",
                "unit_gap",
                "action",
                "sample",
            ]
        )
        for i, row in findings.items():
            w.writerow(row + [int(i in sample)])
    Path(sys.argv[4]).write_text(json.dumps(patch, ensure_ascii=False, indent=1) + "\n")


if __name__ == "__main__":
    analyze(Path(sys.argv[1]), sys.argv[2])
